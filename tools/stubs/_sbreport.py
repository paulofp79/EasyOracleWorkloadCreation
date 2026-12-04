"""Shared code of the simulated Swingbench report tools (compareresults2pdf, results2txt)."""
import os
import sys
import xml.etree.ElementTree as ET

FIELDS = [("BenchmarkName", "Recording Name"), ("AverageTransactionsPerSecond", "Avg TPS"),
          ("TotalCompletedTransactions", "Total Txns"), ("TotalFailedTransactions", "Failed Txns"),
          ("TotalRunTime", "Run Time"), ("NumberOfUsers", "Users"), ("TimeOfRun", "Time Of Run")]


def files_from_argv(argv):
    if "-f" not in argv or argv.index("-f") + 1 >= len(argv):
        print("Missing argument: -f <file1,file2,...> or --ids (the simulation supports files only)")
        sys.exit(1)
    files = [f for f in argv[argv.index("-f") + 1].split(",") if f]
    for f in files:
        if not os.path.isfile(f):
            print("Exception in thread \"main\" java.io.FileNotFoundException: %s (No such file or directory)" % f)
            sys.exit(1)
    return files


def read(path):
    vals = {}
    for el in ET.parse(path).getroot().iter():
        name = el.tag.rsplit("}", 1)[-1]
        if name in dict(FIELDS) and el.text:
            vals[name] = el.text.strip()
    return vals


def table(files):
    """The == Overview == table as results2txt prints it (newest file first)."""
    cols = [os.path.basename(f) for f in reversed(files)]
    rows = [(label, [read(f).get(key, "-") for f in reversed(files)]) for key, label in FIELDS]
    head = ["Metric"] + ["%s (-)" % c for c in cols]
    widths = [max(len(head[0]), *(len(r[0]) for r in rows))]
    for i in range(len(cols)):
        widths.append(max(len(head[i + 1]), *(len(r[1][i]) for r in rows)))
    sep = "+" + "+".join("-" * (w + 2) for w in widths) + "+"
    line = lambda cells: "| " + " | ".join(c.ljust(w) for c, w in zip(cells, widths)) + " |"  # noqa: E731
    out = ["== Overview ==", sep, line(head), sep]
    out += [line([label] + vals) for label, vals in rows]
    out.append(sep)
    return out


def minimal_pdf(lines):
    """A one-page PDF showing the given text lines (enough for a browser to open)."""
    text = "BT /F1 9 Tf 40 800 Td 11 TL " + " ".join(
        "(%s) Tj T*" % ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for ln in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 842] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            "<< /Length %d >>\nstream\n%s\nendstream" % (len(text), text),
            "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>"]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += ("%d 0 obj\n%s\nendobj\n" % (i, o)).encode("latin-1")
    xref = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode()
    out += b"".join(("%010d 00000 n \n" % off).encode() for off in offsets)
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)).encode()
    return out
