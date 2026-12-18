"""Storage-only validation and persistence from the D2 pair and vault libraries."""
import fcntl, hashlib, io, os, re, shutil, stat, tempfile
from contextlib import contextmanager
from pathlib import Path
from PIL import Image

NAMES = ('01-before.png', '02-after.png')
RUN = re.compile(r'[0-9a-f]{32}')
MIB = 1024**2
POLICIES = [(32*MIB,5120*MIB,20480*MIB)]
MASK = (27,42,65)
VIEWPORT = 'viewport-png-v1'
MAX_PNG = 6*MIB
VIEWPORT_CLIP = dict(x=0, y=0, width=1440, height=1080)

def require(ok):
    if not ok: raise ValueError('VAULT_REJECTED')

def directory(p):
    s=p.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid==os.getuid()
            and stat.S_IMODE(s.st_mode)==0o700 and p.absolute()==p.resolve(strict=True))

def regular(p):
    s=p.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_uid==os.getuid()
            and stat.S_IMODE(s.st_mode)==0o600 and 0 < s.st_size <= 32*MIB)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        t=os.fstat(fd)
        require(os.path.samestat(s,t) and t.st_nlink==1)
        data=f.read(s.st_size+1)
        require(len(data)==t.st_size==s.st_size)
        return data

def viewport_png(data):
    # Validate the original browser bytes in memory. Keep the exact file for upload.
    require(type(data) is bytes and 0 < len(data) <= MAX_PNG)
    require(data.endswith(b'\0\0\0\0IEND\xaeB\x60\x82'))
    with Image.open(io.BytesIO(data), formats=['PNG']) as im:
        require(im.size == (VIEWPORT_CLIP['width'], VIEWPORT_CLIP['height'])
                and im.mode in ('RGB', 'RGBA') and not im.is_animated)
        im.verify()
    with Image.open(io.BytesIO(data), formats=['PNG']) as im:
        im.load()
        require(not im.text and not im.getexif())


def viewport_pair(info):
    require(set(info) == set(NAMES))
    formats = {info[n].get('format') for n in NAMES}
    require(formats in ({None}, {VIEWPORT}))
    return formats == {VIEWPORT}


def check(data, receipt):
    if receipt.get('format') == VIEWPORT:
        require(set(receipt) == {'sha256', 'size', 'format', 'clip'})
        require(type(receipt['size']) is int and len(data) == receipt['size'])
        require(receipt['clip'] == VIEWPORT_CLIP and all(type(v) is int for v in receipt['clip'].values()))
        require(hashlib.sha256(data).hexdigest() == receipt['sha256'])
        viewport_png(data)
        return
    # Existing private vault pairs retain their original mask and crop checks.
    require(type(data) is bytes and 0<len(data)<=32*MIB)
    require(hashlib.sha256(data).hexdigest()==receipt['sha256'])
    require(data.endswith(b'\0\0\0\0IEND\xaeB\x60\x82'))
    with Image.open(io.BytesIO(data),formats=['PNG']) as im:
        require(0<im.width<=2304 and 0<im.height<=2304 and not im.is_animated)
        im.verify()
    with Image.open(io.BytesIO(data),formats=['PNG']) as im:
        require(not im.text)
        r=receipt['mask']
        require(len(r)==4 and all(type(n) is int for n in r))
        x,y,a,b=r
        require(0<=x<a<=im.width and 0<=y<b<=im.height and a-x>=80 and b-y>=10)
        require(im.convert('RGB').crop(r).getextrema()==tuple((n,n) for n in MASK))

@contextmanager
def locked(root,run):
    require(type(run) is str and RUN.fullmatch(run))
    directory(root)
    fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        require(os.path.samestat(os.fstat(fd),root.lstat()))
        yield
    finally: os.close(fd)

def pair(folder,expected):
    directory(folder)
    require(set(expected)==set(NAMES)=={p.name for p in folder.iterdir()})
    out={}
    for name in NAMES:
        out[name]=regular(folder/name)
        check(out[name],expected[name])
    return out

def used(root, *, validated_temp=None):
    total=0
    for d in root.iterdir():
        directory(d)
        # The current locked retry is already charged as a full pair by capacity().
        # Only skip the exact directory object just checked, never an unverified prefix.
        if validated_temp is not None and os.path.samestat(d.lstat(),validated_temp):
            require(d.name.startswith('.incoming-') and RUN.fullmatch(d.name[10:]))
            continue
        # Incomplete writes from a crash must be reconciled before accepting more.
        require(RUN.fullmatch(d.name) and {p.name for p in d.iterdir()}==set(NAMES))
        for n in NAMES:
            t=(d/n).lstat()
            require(stat.S_ISREG(t.st_mode) and t.st_nlink==1)
            total+=t.st_size
    return total

def limits(size,previous,available,per_run,total,floor,allocation):
    require(all(type(n) is int and n>=0 for n in (size,previous,available,per_run,total,floor,allocation)))
    require(size<=per_run and previous+size<=total and available>=floor+allocation)

def save(root,run,data,expected,policy):
    with locked(root,run):
        dest=root/run
        require(not os.path.lexists(dest) and set(data)==set(expected)==set(NAMES))
        require(viewport_pair(expected) or data[NAMES[0]]!=data[NAMES[1]])
        for name in NAMES: check(data[name],expected[name])
        size=sum(map(len,data.values()))
        block=os.statvfs(root).f_frsize
        limits(size,used(root),shutil.disk_usage(root).free,*policy,size+4*block)
        with tempfile.TemporaryDirectory(dir=root,prefix='.stage-') as tmp:
            stage=Path(tmp)
            for n in NAMES:
                with (stage/n).open('xb') as out:
                    out.write(data[n])
                    out.flush()
                    os.fsync(out.fileno())
            require(pair(stage,expected)==data and shutil.disk_usage(root).free>=policy[2])
            os.rename(stage,dest)

def export(root,run,expected):
    with locked(root,run):
        return pair(root/run,expected)


LIMITS = POLICIES[0]
class Stop(Exception):pass
def must(ok,code):
    if not ok:raise Stop(code)
def digest(data):return hashlib.sha256(data).hexdigest()
def integer(n,low,high):return type(n)==int and low<=n<=high
def pixels(data,meta):
    must(type(data)==bytes and 0<len(data)<240000 and digest(data)==meta['sha256'],'HASH')
    must(set(meta)=={'sha256','mask','masks','clip','size'} and len(data)==meta['size'],'META')
    c=meta['clip'];must(set(c)=={'x','y','width','height'} and all(integer(n,0,4096) for n in c.values()) and 320<=c['width']<=550 and 220<c['height']<=2304 and c['x']+c['width']<=1440,'CLIP')
    must(data.endswith(b'\0\0\0\0IEND\xaeB\x60\x82'),'PNG_END')
    with Image.open(io.BytesIO(data),formats=['PNG']) as im:
        must(im.size==(c['width'],c['height']) and not im.is_animated and im.mode in ('RGB','RGBA'),'DIMENSIONS')
        im.verify()
    with Image.open(io.BytesIO(data),formats=['PNG']) as im:
        im.load()
        must(not im.text and not im.getexif() and (im.mode!='RGBA' or im.getchannel('A').getextrema()==(255,255)),'METADATA')
        a=im.convert('RGB')
        masks=meta['masks']
        must(type(masks)==list and 2<=len(masks)<=220 and meta['mask'] in masks,'MASKS')
        must(len(set(tuple(r) for r in masks))==len(masks),'MASKS')
        for x,y,u,v in masks:
            must(all(type(z)==int for z in (x,y,u,v)) and 0<=x<u<=a.width and 0<=y<v<=a.height,'MASK_BOUNDS')
            must(a.crop((x,y,u,v)).getextrema()==tuple((b,b) for b in MASK),'MASK_PIXELS')
        x,y,u,v=meta['mask'];must(u-x>=80 and v-y>=10,'MASK_ANCHOR')
def validate(frames,info):
    must(set(frames)==set(info)==set(NAMES),'PAIR_MISSING')
    if viewport_pair(info):
        for n in NAMES: check(frames[n],info[n])
    else:
        for n in NAMES:pixels(frames[n],info[n])
        must(frames[NAMES[0]]!=frames[NAMES[1]],'IDENTICAL')
    must(sum(map(len,frames.values()))<=LIMITS[0],'QUOTA')
