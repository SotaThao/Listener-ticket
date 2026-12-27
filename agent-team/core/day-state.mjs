// Day reports may run late. Record changes to the few figures that have no ticket history.
const groups = `SELECT count(*) FROM (SELECT 1 FROM tin_den WHERE trang_thai = 'hoi-owner' GROUP BY kenh, coalesce(nhom, ma))`
const unclear = `SELECT count(*) FROM tin WHERE trang_thai = 'khong-ro' AND ticket IS NOT NULL`
const broken = `SELECT json_group_array(ma ORDER BY ma) FROM kenh JOIN ket_noi ON ten = substr(ma, 1, instr(ma, ':') - 1) WHERE loi <> ''`
const save = (kind, query) => `INSERT INTO moc_ngay (loai, luc, gia_tri) VALUES ('${kind}', luc_bao_cao(), (${query}))
  ON CONFLICT (loai, luc) DO UPDATE SET gia_tri = excluded.gia_tri;`

/** Temporary triggers belong to this connection only. The change and its date are in the same transaction. */
export function trackDay(db, lost) {
  db.function('luc_bao_cao', () => Date.now())
  if (!db.prepare("SELECT 1 FROM sqlite_master WHERE name = 'moc_ngay'").get()) db.exec(`
    CREATE TABLE moc_ngay (loai TEXT NOT NULL, luc INTEGER NOT NULL, gia_tri TEXT NOT NULL, PRIMARY KEY (loai, luc)) STRICT;
    CREATE TABLE moc_may (ten TEXT NOT NULL, luc INTEGER NOT NULL, nghi INTEGER, den INTEGER, PRIMARY KEY (ten, luc)) STRICT;
    INSERT INTO moc_may SELECT ten, luc, nghi, NULL FROM may;
    ${save('nhom', groups)} ${save('tin', unclear)} ${save('kenh', broken)}`)

  // No row per heartbeat. Only a gap, maintenance or removal closes a span. A null rest flag marks removal.
  const close = `UPDATE moc_may SET den = old.luc + ${lost} WHERE ten = old.ten AND den IS NULL;`
  const start = (name, time, rest) => `INSERT INTO moc_may VALUES (${name}, ${time}, ${rest}, NULL)
    ON CONFLICT (ten, luc) DO UPDATE SET nghi = excluded.nghi, den = NULL;`
  db.exec(`
    CREATE TEMP TRIGGER may_vao AFTER INSERT ON main.may
      BEGIN ${start('new.ten', 'new.luc', 'new.nghi')} END;
    CREATE TEMP TRIGGER may_doi AFTER UPDATE OF luc, nghi ON main.may
      WHEN new.nghi <> old.nghi OR new.luc - old.luc > ${lost}
      BEGIN ${close} ${start('new.ten', 'CASE WHEN new.nghi <> old.nghi THEN luc_bao_cao() ELSE new.luc END', 'new.nghi')} END;
    CREATE TEMP TRIGGER may_roi AFTER DELETE ON main.may
      BEGIN ${close} ${start('old.ten', 'luc_bao_cao()', 'NULL')} END;
    CREATE TEMP TRIGGER nhom_doi AFTER UPDATE OF trang_thai, nhom ON main.tin_den
      WHEN old.trang_thai = 'hoi-owner' OR new.trang_thai = 'hoi-owner'
      BEGIN ${save('nhom', groups)} END;
    CREATE TEMP TRIGGER tin_doi AFTER UPDATE OF trang_thai ON main.tin
      WHEN old.trang_thai = 'khong-ro' OR new.trang_thai = 'khong-ro'
      BEGIN ${save('tin', unclear)} END;
    CREATE TEMP TRIGGER kenh_them AFTER INSERT ON main.kenh BEGIN ${save('kenh', broken)} END;
    CREATE TEMP TRIGGER loi_them AFTER INSERT ON main.ket_noi WHEN new.loi IS NOT NULL BEGIN ${save('kenh', broken)} END;
    CREATE TEMP TRIGGER loi_doi AFTER UPDATE OF loi ON main.ket_noi WHEN old.loi IS NOT new.loi BEGIN ${save('kenh', broken)} END;`)
}

export function dayState(db, to, lost) {
  const last = db.prepare('SELECT gia_tri FROM moc_ngay WHERE loai = ? AND luc <= ? ORDER BY luc DESC LIMIT 1')
  const value = (kind, fallback) => JSON.parse(last.get(kind, to)?.gia_tri ?? fallback)
  const machines = db.prepare(`SELECT m.ten, m.nghi, coalesce(m.den, may.luc + ?) >= ? noi
    FROM moc_may m LEFT JOIN may ON may.ten = m.ten
    WHERE (m.ten, m.luc) IN (SELECT ten, max(luc) FROM moc_may WHERE luc <= ? GROUP BY ten)
    AND m.nghi IS NOT NULL ORDER BY m.ten`).all(lost, to, to)
  return { groups: value('nhom', '0'), unclear: value('tin', '0'), broken: value('kenh', '[]'), machines }
}
