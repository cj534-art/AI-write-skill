"""Render a trusted, standalone XeLaTeX figure to one vector PDF and a PNG."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def run(args, cwd):
    process = subprocess.run(args, cwd=str(cwd), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=120)
    output = process.stdout.decode("utf-8", errors="replace")
    if process.returncode:
        raise RuntimeError("{} failed:\n{}".format(args[0], output[-2200:]))
    return output


def render(source, output_dir, dpi, replace):
    if not source.is_file() or source.suffix.lower() != ".tex":
        raise ValueError("Expected a standalone .tex file.")
    for tool in ("xelatex", "pdftoppm"):
        if not shutil.which(tool):
            raise RuntimeError("{} is not on PATH.".format(tool))
    output_dir.mkdir(parents=True, exist_ok=True)
    targets = [output_dir / (source.stem + ext) for ext in (".pdf", ".png")]
    for path in targets:
        if path.is_symlink() or (path.exists() and not replace):
            raise FileExistsError("Will not overwrite {}. Choose another output directory.".format(path))
    # Keep auxiliary files and failed exports out of the manuscript.
    with tempfile.TemporaryDirectory(dir=str(output_dir), prefix="figure-") as temp:
        work = Path(temp)
        log = run(["xelatex", "-no-shell-escape", "-halt-on-error", "-file-line-error",
                   "-interaction=nonstopmode", "-jobname=figure",
                   "-output-directory=" + work.as_posix(), source.as_posix()], source.parent)
        pdf = work / "figure.pdf"
        if not pdf.is_file():
            raise RuntimeError("No PDF generated. Check the TeX document and content.")
        warnings = [line for line in log.splitlines() if
                    re.search(r"Missing character:|Overfull \\[hv]box|undefined references|"
                              r"LaTeX Font Warning|Label\(s\) may have changed", line)]
        if warnings:
            print("\n".join(warnings), file=sys.stderr)
        # Do not silently truncate multi-page sources to their first page.
        run(["pdftoppm", "-f", "1", "-l", "2", "-png", "-r", str(dpi),
             "figure.pdf", "page"], work)
        pages = list(work.glob("page-*.png"))
        if len(pages) != 1:
            raise ValueError("Expected a one-page figure. Split the source and render again.")
        for src, dst in zip((pdf, pages[0]), targets):
            shutil.copyfile(src, dst)
            print(dst)
        if warnings:
            print("Review the warnings and inspect the exported figure.", file=sys.stderr)
            return 1
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Trusted standalone .tex figure")
    parser.add_argument("--out", type=Path, help="Output directory (default: source directory)")
    parser.add_argument("--dpi", type=int, default=300, help="PNG resolution (default: 300)")
    parser.add_argument("--replace", action="store_true", help="Replace earlier exports of this figure")
    args = parser.parse_args()
    if args.dpi < 1:
        parser.error("--dpi must be positive")
    source = args.source.resolve()
    try:
        return render(source, (args.out or source.parent).resolve(), args.dpi, args.replace)
    except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
