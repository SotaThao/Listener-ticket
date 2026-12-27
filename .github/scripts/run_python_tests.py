"""Run Python unittest suites for CI with explicit skip reporting and runtime filtering."""

import argparse
import ast
import importlib
import importlib.util
import os
from pathlib import Path
import sys
import traceback
import unittest


ROOT = Path(__file__).resolve().parents[2]
PRIVATE_PKG = "agentfleet_common"


def is_private_pkg_error(exc):
    """Return True only when a ModuleNotFoundError is caused by the private package."""
    if not isinstance(exc, ModuleNotFoundError):
        return False
    name = exc.name or ""
    return name == PRIVATE_PKG or name.startswith(PRIVATE_PKG + ".")


def format_origin(exc):
    """Return the repo-relative file and line where the exception originated."""
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return "không rõ vị trí"
    last = frames[-1]
    try:
        rel = Path(last.filename).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        rel = Path(last.filename).name
    return f"{rel}:{last.lineno}"


def write_summary(markdown):
    """Append a Markdown summary to GITHUB_STEP_SUMMARY when running on GitHub Actions."""
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(markdown + "\n")


def compute_counts(result):
    """Compute counts so skipped and private-package-blocked tests are never counted as passed."""
    failed = len(result.failures)
    errored = len(result.errors)
    skipped = len(result.skipped)
    unexpected = len(result.unexpectedSuccesses)
    blocked = len(getattr(result, "blocked_test_ids", ()))
    passed = result.testsRun - failed - errored - skipped - unexpected - blocked
    return passed, failed, errored, skipped, unexpected, blocked


class ListenerTestResult(unittest.TextTestResult):
    """Separate tests that stop on a lazy import of the private package from real failures."""

    def __init__(self, stream, descriptions, verbosity):
        super().__init__(stream, descriptions, verbosity)
        self.private_pkg_blocked = []
        self.blocked_test_ids = set()

    def _record_private_block(self, parent_test, item_id, exc):
        origin = format_origin(exc)
        self.private_pkg_blocked.append((item_id, exc.name, origin))
        self.blocked_test_ids.add(parent_test.id())
        if self.showAll:
            self.stream.writeln(f"chưa chạy được vì thiếu gói riêng ({exc.name} tại {origin})")
            self.stream.flush()
        elif self.dots:
            self.stream.write("P")
            self.stream.flush()

    def addError(self, test, err):
        exc = err[1] if err and len(err) > 1 else None
        if is_private_pkg_error(exc):
            self._record_private_block(test, test.id(), exc)
            return
        super().addError(test, err)

    def addSubTest(self, test, subtest, err):
        if err is not None:
            exc = err[1] if len(err) > 1 else None
            if not issubclass(err[0], test.failureException) and is_private_pkg_error(exc):
                self._record_private_block(test, subtest.id(), exc)
                return
        super().addSubTest(test, subtest, err)


def self_check_listener_filter():
    """Verify the runtime filter only separates direct/lazy agentfleet_common ModuleNotFoundError."""
    import io

    def run_case(case_cls):
        suite = unittest.TestLoader().loadTestsFromTestCase(case_cls)
        runner = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0, resultclass=ListenerTestResult)
        return runner.run(suite)

    class PrivateAndPass(unittest.TestCase):
        def test_lazy_private(self):
            raise ModuleNotFoundError("No module named 'agentfleet_common.ai_transport'", name="agentfleet_common.ai_transport")

        def test_sibling_passes(self):
            self.assertEqual(1 + 1, 2)

    r1 = run_case(PrivateAndPass)
    passed, failed, errored, skipped, unexpected, blocked = compute_counts(r1)
    assert r1.wasSuccessful() and passed == 1 and blocked == 1 and errored == 0 and failed == 0
    assert len(r1.private_pkg_blocked) == 1 and r1.private_pkg_blocked[0][0].endswith(".test_lazy_private")

    class OtherImportError(unittest.TestCase):
        def test_other_missing(self):
            raise ModuleNotFoundError("No module named 'some_other_pkg'", name="some_other_pkg")

    r2 = run_case(OtherImportError)
    assert not r2.wasSuccessful() and len(r2.errors) == 1 and len(r2.private_pkg_blocked) == 0

    class CaughtThenAssertion(unittest.TestCase):
        def test_caught_and_failed(self):
            try:
                raise ModuleNotFoundError("No module named 'agentfleet_common'", name="agentfleet_common")
            except ModuleNotFoundError:
                self.fail("failed after catching private import")

    r3 = run_case(CaughtThenAssertion)
    assert not r3.wasSuccessful() and len(r3.failures) == 1 and len(r3.private_pkg_blocked) == 0

    class CaughtThenWrapped(unittest.TestCase):
        def test_wrapped(self):
            try:
                raise ModuleNotFoundError("No module named 'agentfleet_common'", name="agentfleet_common")
            except ModuleNotFoundError as exc:
                raise RuntimeError("wrapped error") from exc

    r4 = run_case(CaughtThenWrapped)
    assert not r4.wasSuccessful() and len(r4.errors) == 1 and len(r4.private_pkg_blocked) == 0


def format_skips(result):
    """Format skipped unittest cases with their reasons in Vietnamese."""
    if not result.skipped:
        return []
    lines = ["", "### Các bài kiểm thử bị bỏ qua (không tính vào Đạt)"]
    for test_case, reason in result.skipped:
        text = (reason or "").strip() or "không ghi lý do"
        lines.append(f"- `{test_case.id()}` — lý do: {text}")
    return lines


def print_skips_stdout(result):
    """Print every skipped test and its reason clearly in job logs."""
    if not result.skipped:
        return
    print("\nCác bài kiểm thử bị bỏ qua (không tính vào Đạt):")
    for test_case, reason in result.skipped:
        text = (reason or "").strip() or "không ghi lý do"
        print(f"  - {test_case.id()}: {text}")


def run_unittest_mode(title, start_dir, pattern):
    """Discover and run a standard unittest suite."""
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=start_dir, pattern=pattern)
    if suite.countTestCases() == 0:
        print(f"Không tìm thấy bài kiểm thử nào trong {start_dir} (mẫu {pattern}).", file=sys.stderr)
        return 2

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    passed, failed, errored, skipped, unexpected, _ = compute_counts(result)
    ok = result.wasSuccessful()

    lines = [
        f"## {title}",
        "",
        f"- **Trạng thái:** {'Đạt' if ok else 'Thất bại'}",
        "",
        "| Tổng | Đạt | Trượt | Lỗi | Bỏ qua |",
        "|---:|---:|---:|---:|---:|",
        f"| {result.testsRun} | {passed} | {failed + unexpected} | {errored} | {skipped} |",
        *format_skips(result),
        "",
    ]
    write_summary("\n".join(lines))
    print_skips_stdout(result)
    return 0 if ok else 1


def find_lazy_imports(path):
    """Return module names imported inside function definitions of a test file."""
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    targets = []

    def walk_body(nodes, in_func, in_import_try):
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                walk_body(node.body, True, in_import_try)
            elif isinstance(node, ast.Try):
                catches_import = any(
                    handler.type is None
                    or (isinstance(handler.type, ast.Name)
                        and handler.type.id in {"ImportError", "ModuleNotFoundError", "Exception"})
                    for handler in node.handlers
                )
                walk_body(node.body, in_func, in_import_try or catches_import)
                for handler in node.handlers:
                    walk_body(handler.body, in_func, in_import_try)
                walk_body(node.orelse, in_func, in_import_try)
                walk_body(node.finalbody, in_func, in_import_try)
            elif in_func and not in_import_try:
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        targets.append(alias.name)
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    targets.append(node.module)
                else:
                    for child in ast.iter_child_nodes(node):
                        if hasattr(child, "body") and isinstance(child.body, list):
                            walk_body(child.body, in_func, in_import_try)
                        if hasattr(child, "orelse") and isinstance(child.orelse, list):
                            walk_body(child.orelse, in_func, in_import_try)
            else:
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Try)):
                        walk_body([child], in_func, in_import_try)
                    elif hasattr(child, "body") and isinstance(child.body, list):
                        walk_body(child.body, in_func, in_import_try)
                    if hasattr(child, "orelse") and isinstance(child.orelse, list):
                        walk_body(child.orelse, in_func, in_import_try)

    walk_body(tree.body, False, False)
    return sorted(set(targets))


def load_module_standalone(path):
    """Load a test file directly by path without importing listener/tests/__init__.py."""
    name = path.stem
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot create module spec for {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def run_listener_mode(title):
    """Discover runnable listener/tests modules at runtime from real imports."""
    self_check_listener_filter()
    print("Tự kiểm tra quy tắc lọc lỗi thiếu gói riêng: Đạt.")
    tests_dir = ROOT / "listener" / "tests"
    test_files = sorted(tests_dir.glob("test_*.py"))
    if not test_files:
        print("Không tìm thấy tệp test_*.py nào trong listener/tests.", file=sys.stderr)
        return 2

    runnable = []
    left_out = []
    import_errors = []

    for path in test_files:
        try:
            module = load_module_standalone(path)
        except ModuleNotFoundError as exc:
            if is_private_pkg_error(exc):
                left_out.append((path.name, f"thiếu gói riêng `{exc.name}` (tại `{format_origin(exc)}`)"))
            else:
                import_errors.append((path.name, f"{type(exc).__name__}: {exc} (tại {format_origin(exc)})"))
            continue
        except ImportError as exc:
            if "attempted relative import" in str(exc):
                # Confirm via real package import whether the relative import fails only due to agentfleet_common.
                try:
                    importlib.import_module(f"tests.{path.stem}")
                except ModuleNotFoundError as pkg_exc:
                    if is_private_pkg_error(pkg_exc):
                        left_out.append((
                            path.name,
                            f"dùng import tương đối trong gói `tests`; thiếu gói riêng `{pkg_exc.name}` (tại `{format_origin(pkg_exc)}`)",
                        ))
                        continue
                    import_errors.append((path.name, f"{type(pkg_exc).__name__}: {pkg_exc} (tại {format_origin(pkg_exc)})"))
                    continue
                except Exception as pkg_exc:
                    import_errors.append((path.name, f"{type(pkg_exc).__name__}: {pkg_exc} (tại {format_origin(pkg_exc)})"))
                    continue
            import_errors.append((path.name, f"{type(exc).__name__}: {exc} (tại {format_origin(exc)})"))
            continue
        except Exception as exc:
            import_errors.append((path.name, f"{type(exc).__name__}: {exc} (tại {format_origin(exc)})"))
            continue

        # Also probe lazy imports declared inside test methods to catch private-package dependencies.
        lazy_blocked = None
        for target in find_lazy_imports(path):
            try:
                importlib.import_module(target)
            except ModuleNotFoundError as exc:
                if is_private_pkg_error(exc):
                    lazy_blocked = (
                        f"import trong hàm kiểm thử (`{target}`) thiếu gói riêng `{exc.name}` (tại `{format_origin(exc)}`)"
                    )
                    break
            except Exception:
                # Non-private errors in conditional function imports are left for test execution to judge.
                pass

        if lazy_blocked:
            sys.modules.pop(path.stem, None)
            left_out.append((path.name, lazy_blocked))
        else:
            runnable.append((path.name, module))

    print(f"Tổng số tệp trong listener/tests: {len(test_files)}")
    print(f"Chạy được không cần {PRIVATE_PKG}: {len(runnable)}")
    print(f"Bỏ lại do thiếu gói riêng {PRIVATE_PKG}: {len(left_out)}")
    print(f"Lỗi import khác: {len(import_errors)}")

    if left_out:
        print(f"\nDanh sách tệp bị bỏ lại do thiếu gói riêng {PRIVATE_PKG}:")
        for filename, reason in left_out:
            print(f"  - {filename}: {reason}")

    if import_errors:
        print("\nLỗi import ngoài gói riêng (làm trượt job):", file=sys.stderr)
        for filename, detail in import_errors:
            print(f"  - {filename}: {detail}", file=sys.stderr)
        lines = [
            f"## {title}",
            "",
            "- **Trạng thái:** Thất bại (có lỗi import không phải do `agentfleet_common`)",
            "",
            "### Lỗi import không hợp lệ",
            *[f"- `{filename}` — {detail}" for filename, detail in import_errors],
            "",
        ]
        write_summary("\n".join(lines))
        return 1

    if not runnable:
        print("Không có tệp kiểm thử listener nào chạy được.", file=sys.stderr)
        return 1

    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for _, module in runnable:
        suite.addTests(loader.loadTestsFromModule(module))

    runner = unittest.TextTestRunner(verbosity=2, resultclass=ListenerTestResult)
    result = runner.run(suite)
    passed, failed, errored, skipped, unexpected, blocked = compute_counts(result)
    ok = result.wasSuccessful()

    blocked_lines = []
    if result.private_pkg_blocked:
        blocked_lines = [
            "",
            f"### Chưa chạy được vì thiếu gói riêng ({len(result.private_pkg_blocked)} bài, không tính vào Đạt)",
            *[f"- `{item_id}` — thiếu `{pkg}` (tại `{origin}`)" for item_id, pkg, origin in result.private_pkg_blocked],
        ]
        print(f"\nChưa chạy được vì thiếu gói riêng ({len(result.private_pkg_blocked)} bài, không tính vào Đạt):")
        for item_id, pkg, origin in result.private_pkg_blocked:
            print(f"  - {item_id}: thiếu {pkg} (tại {origin})")

    lines = [
        f"## {title}",
        "",
        f"- **Trạng thái:** {'Đạt' if ok else 'Thất bại'}",
        f"- **Tệp kiểm thử:** {len(test_files)} tổng · {len(runnable)} đã chạy · {len(left_out)} bỏ lại vì thiếu gói riêng `{PRIVATE_PKG}`",
        "",
        "| Tổng bài test | Đạt | Trượt | Lỗi | Bỏ qua | Chưa chạy được vì thiếu gói riêng |",
        "|---:|---:|---:|---:|---:|---:|",
        f"| {result.testsRun} | {passed} | {failed + unexpected} | {errored} | {skipped} | {blocked} |",
        *format_skips(result),
        *blocked_lines,
        "",
        f"### Danh sách {len(runnable)} tệp đã chạy",
        *[f"- `{filename}`" for filename, _ in runnable],
        "",
        f"<details><summary>Danh sách {len(left_out)} tệp bỏ lại vì thiếu gói riêng <code>{PRIVATE_PKG}</code> (tìm ở lúc chạy)</summary>",
        "",
        *[f"- `{filename}` — {reason}" for filename, reason in left_out],
        "",
        "</details>",
        "",
    ]
    write_summary("\n".join(lines))
    print_skips_stdout(result)
    return 0 if ok else 1


def main():
    parser = argparse.ArgumentParser(description="CI runner for Python unittest suites.")
    parser.add_argument("--mode", choices=("unittest", "listener"), required=True)
    parser.add_argument("--title", default=os.environ.get("TEST_TITLE", "Kiểm thử Python"))
    parser.add_argument("--start-dir", default=".")
    parser.add_argument("--pattern", default="test_*.py")
    args = parser.parse_args()

    if args.mode == "unittest":
        return run_unittest_mode(args.title, args.start_dir, args.pattern)
    return run_listener_mode(args.title)


if __name__ == "__main__":
    raise SystemExit(main())
