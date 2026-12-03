"""Generate numeric tables and parity fixtures from the two pinned CC BY 4.0 supplements."""
import hashlib
import json
from pathlib import Path
import sys

from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string as col

ROOT = Path(__file__).resolve().parents[1]
AMP = "e29d02e79ac6475f21043f853d786de86f17de3a0cf483039b362379dc4e8e51"
MICA = "6af5799c9c15ce3cdf103845aabdeb1a2cf22a86cd1ada349b718b13784605cc"


def book(path, digest):
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest, path
    return load_workbook(path, read_only=True, data_only=True)


def row(sheet, n, first, last):
    return next(sheet.iter_rows(min_row=n, max_row=n, min_col=col(first),
                                max_col=col(last), values_only=True))


def main(amph, mica):
    amp, mic = book(amph, AMP), book(mica, MICA)
    models, examples = {}, {}
    for kind, calc, coeff, in_last, out_start, out_keys in (
        ("amphibole_li_free", amp["Calculation for Li-free AMPH"], amp["Norm-coeff"], "W", "CG",
         "T.Si T.Al T.Ti T.sum C.Al C.Ti C.Fe3+ C.Cr C.Ni C.Zn C.Mn C.Mg C.Fe2+ C.Li C.sum B.Mn B.Fe2+ B.Mg B.Li B.Ca B.Na B.sum A.Ca A.Na A.K A.sum W.OH W.F W.Cl W.O2- W.sum Fe_total Fe3+ Fe2+ Fe3+/ΣFe"),
        ("amphibole_li_bearing", amp["Calculation for Li-bearing AMPH"], amp["Li-coeff"], "W", "CG",
         "T.Si T.Al T.Ti T.sum C.Al C.Ti C.Fe3+ C.Cr C.Ni C.Zn C.Mn C.Mg C.Fe2+ C.Li C.sum B.Mn B.Fe2+ B.Mg B.Li B.Ca B.Na B.sum A.Ca A.Na A.K A.sum W.OH W.F W.Cl W.O2- W.sum Fe_total Fe3+ Fe2+ Fe3+/ΣFe"),
        ("biotite", mic["Formula Calulation"], mic["Formula Calulation"], "S", "CM",
         "T.Si T.Al T.Fe3+ T.sum M.Al M.Mg M.Fe2+ M.Fe3+ M.Ti M.Cr M.Mn M.Ni M.Li M.sum M.vacancy A.K A.Na A.Ba A.Ca A.sum A.vacancy W.F W.Cl W.OH W.O2- Fe3+/ΣFe"),
    ):
        is_mica = kind == "biotite"
        if is_mica:
            models[kind] = [row(coeff, n, "BK", "BX") for n in range(2, 10)]
        else:
            models[kind] = [row(coeff, n, "C", "P" if kind.endswith("bearing") else "O") for n in range(2, 15)]
        headers = row(calc, 10 if is_mica else 2, "E" if is_mica else "G", in_last)
        entries = []
        for n in (range(11, 23) if is_mica else range(3, 15)):
            data = row(calc, n, "E" if is_mica else "G", in_last)
            if not isinstance(data[0], (float, int)) or not data[0]:
                continue
            inputs = {("FeOt" if key in {"FeOT", "FeOtot"} else key): value or 0
                      for key, value in zip(headers, data) if key not in {"FeO", "Fe2O3"}}
            raw = row(calc, n, out_start, "DL" if is_mica else "DO")
            predicted = {key: (0 if v is None else v) for key, v in zip(out_keys.split(), raw)}
            if not all(isinstance(v, (int, float)) for v in predicted.values()):
                continue
            ox = row(calc, n, "V" if is_mica else "Z", "W" if is_mica else "AA")
            entries.append({"row": n, "inputs": inputs, "prediction": predicted, "Fe_oxides": ox})
        examples[kind] = entries
    out = ROOT / "src/petrolab/li_pcr_coefficients.py"
    out.write_text(
        '"""Coefficients extracted from Zhang (2020), CC BY 4.0. See docs/product/LI_PCR_MODELS.md."""\n\n'
        + "COEFFICIENTS = " + repr(models) + "\n", encoding="utf-8")
    (ROOT / "tests/li_pcr_workbook_examples.json").write_text(json.dumps(examples, indent=2, ensure_ascii=False) + "\n",
                                                           encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
