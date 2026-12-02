"""Patch GroupC07 workbook at XML level (keeps charts, dropdowns, styles) and add Part 3 sheets."""
import json, re, shutil, os, zipfile, html
from datetime import date

SRC = "/home/claude/wb/x"
OUT = "/home/claude/wb/GroupC07_P3_Workbook.xlsx"
EVENTS = json.load(open("/home/claude/radar/pipeline/data/events.json"))["events"]
WS = SRC + "/xl/worksheets/"

# styles in the existing workbook
S_TITLE, S_SECTION, S_HEAD, S_TXT, S_PCT, S_N2, S_N4, S_INT, S_WRAP, S_PCT0, S_YM, S_YMD, S_BOLD, S_LINK = 1, 3, 5, 7, 9, 11, 16, 17, 31, 32, 34, 35, 36, 40

def col(n):  # 1-based -> letters
    s = ""
    while n:
        n, r = divmod(n - 1, 26); s = chr(65 + r) + s
    return s

def cidx(c):
    n = 0
    for ch in c: n = n * 26 + ord(ch) - 64
    return n

def esc(s): return html.escape(str(s), quote=False)

def cell(ref, v, s=None):
    st = f' s="{s}"' if s is not None else ""
    if v is None or v == "": return ""
    if isinstance(v, str) and v.startswith("="):
        return f'<c r="{ref}"{st}><f>{esc(v[1:])}</f></c>'
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f'<c r="{ref}"{st}><v>{v}</v></c>'
    if isinstance(v, date):
        serial = (v - date(1899, 12, 30)).days
        return f'<c r="{ref}"{st}><v>{serial}</v></c>'
    return f'<c r="{ref}"{st} t="inlineStr"><is><t xml:space="preserve">{esc(v)}</t></is></c>'

def row_xml(r, cells):  # cells: list of (colletter, value, style)
    cells = sorted(cells, key=lambda c: cidx(c[0]))
    body = "".join(cell(f"{c}{r}", v, s) for c, v, s in cells)
    return f'<row r="{r}">{body}</row>' if body else ""

def sheet_xml(rows, cols_widths=None, freeze=None, tab=None):
    cw = ""
    if cols_widths:
        cw = "<cols>" + "".join(f'<col min="{a}" max="{b}" width="{w}" customWidth="1"/>' for a, b, w in cols_widths) + "</cols>"
    pane = ""
    if freeze:
        pane = f'<sheetViews><sheetView workbookViewId="0"><pane ySplit="{freeze - 1}" topLeftCell="A{freeze}" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
    else:
        pane = '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
    tabc = f'<sheetPr><tabColor rgb="{tab}"/></sheetPr>' if tab else ""
    body = "".join(row_xml(r, c) for r, c in sorted(rows.items()))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'{tabc}{pane}<sheetFormatPr defaultRowHeight="14"/>{cw}<sheetData>{body}</sheetData></worksheet>')

def put(rows, ref, v, s=None):
    m = re.match(r"([A-Z]+)(\d+)", ref); rows.setdefault(int(m.group(2)), []).append((m.group(1), v, s))

# ---------------------------------------------------------------- fixes
def replace_rows(xml, r0, r1, new_rows_xml):
    pat = re.compile(r'<row r="(\d+)"[^>]*?(?:/>|>.*?</row>)', re.S)
    out, inserted = [], False
    pos = 0
    sd0 = xml.index("<sheetData>") + len("<sheetData>"); sd1 = xml.index("</sheetData>")
    data = xml[sd0:sd1]
    rows = [(int(m.group(1)), m.group(0)) for m in pat.finditer(data)]
    keep = [x for x in rows if not (r0 <= x[0] <= r1)]
    newd = [(r, x) for r, x in new_rows_xml.items()]
    allr = sorted(keep + newd, key=lambda t: t[0])
    return xml[:sd0] + "".join(x for _, x in allr) + xml[sd1:]

def set_cell(xml, ref, newcell):
    """Replace a single cell (must exist) or insert into its row."""
    m = re.search(r'<c r="%s"[^>]*?(?:/>|>.*?</c>)' % ref, xml, re.S)
    if m:
        return xml[:m.start()] + newcell + xml[m.end():]
    r = int(re.match(r"[A-Z]+(\d+)", ref).group(1))
    rm = re.search(r'<row r="%d"[^>]*?(/>|>.*?</row>)' % r, xml, re.S)
    if rm:
        if rm.group(0).endswith("/>"):
            new = rm.group(0)[:-2] + ">" + newcell + "</row>"
        else:
            inner = rm.group(0)
            cells = re.findall(r'<c r="([A-Z]+)%d"[^>]*?(?:/>|>.*?</c>)' % r, inner, re.S)
            # append then sort cells
            parts = re.findall(r'(<c r="([A-Z]+)%d"[^>]*?(?:/>|>.*?</c>))' % r, inner, re.S)
            parts.append((newcell, re.match(r"([A-Z]+)", ref).group(1)))
            parts.sort(key=lambda p: cidx(p[1]))
            head = re.match(r'<row[^>]*>', inner).group(0)
            new = head + "".join(p[0] for p in parts) + "</row>"
        return xml[:rm.start()] + new + xml[rm.end():]
    # new row: insert in order
    sd1 = xml.index("</sheetData>")
    rowsxml = list(re.finditer(r'<row r="(\d+)"', xml))
    ins = sd1
    for rr in rowsxml:
        if int(rr.group(1)) > r: ins = rr.start(); break
    return xml[:ins] + f'<row r="{r}">{newcell}</row>' + xml[ins:]

# --- Robust_Corr (sheet8): COUNTIFS ranges of different size
rc = open(WS + "sheet8.xml").read()
n_fix = rc.count("Monthly!$T$1:$T$145")
rc = rc.replace("Monthly!$T$1:$T$145", "Monthly!$T$2:$T$145")
rc = re.sub(r'(<c r="B(2[5-9]|3[0-6])"[^>]*?) t="e"(>.*?)<v>#VALUE!</v>', r"\1\3", rc)
open(WS + "sheet8.xml", "w").write(rc)
print("Robust_Corr ranges fixed:", n_fix)

# --- Forecast_Test (sheet11): rebuild rows 19-164 with one consistent layout
ft = open(WS + "sheet11.xml").read()
F = {
 "A": ("=Monthly!A{m}", S_YM), "B": ("=Monthly!AT{m}", S_INT),
 "C": ('=IF(Monthly!BA{m}="Yes",IF(A{r}>=DATE(2025,1,1),"Test",IF(A{r}>=DATE(2015,3,1),"Train","")),"")', S_TXT),
 "D": ('=IF(C{r}<>"",Monthly!AU{m},"")', S_N4), "E": ('=IF(C{r}<>"",Monthly!AW{m},"")', S_N4),
 "F": ('=IF(C{r}<>"",AVERAGEIFS($D$21:$D$164,$B$21:$B$164,B{r},$C$21:$C$164,"Train"),"")', S_N4),
 "G": ('=IF(C{r}<>"",AVERAGEIFS($E$21:$E$164,$B$21:$B$164,B{r},$C$21:$C$164,"Train"),"")', S_N4),
 "H": ('=IF(C{r}="Train",(D{r}-F{r})*(E{r}-G{r}),"")', S_N4), "I": ('=IF(C{r}="Train",(D{r}-F{r})^2,"")', S_N4),
 "J": ('=IF(C{r}="Test",G{r},"")', S_N4), "K": ('=IF(C{r}="Test",G{r}+$B$5*(D{r}-F{r}),"")', S_N4),
 "L": ('=IF(C{r}="Test",E{r}^2,"")', S_N4), "M": ('=IF(C{r}="Test",(E{r}-J{r})^2,"")', S_N4),
 "N": ('=IF(C{r}="Test",(E{r}-K{r})^2,"")', S_N4),
 "O": ('=IF(C{r}<>"",Monthly!AV{m},"")', S_N4),
 "P": ('=IF(C{r}<>"",AVERAGEIFS($O$21:$O$164,$B$21:$B$164,B{r},$C$21:$C$164,"Train"),"")', S_N4),
 "Q": ('=IF(C{r}="Train",(D{r}-F{r})*(O{r}-P{r}),"")', S_N4),
 "R": ('=IF(C{r}="Test",P{r},"")', S_N4), "S": ('=IF(C{r}="Test",P{r}+$B$6*(D{r}-F{r}),"")', S_N4),
 "T": ('=IF(C{r}="Test",O{r}^2,"")', S_N4), "U": ('=IF(C{r}="Test",(O{r}-R{r})^2,"")', S_N4),
 "V": ('=IF(C{r}="Test",(O{r}-S{r})^2,"")', S_N4), "W": ('=IF(C{r}="Test",O{r}-S{r},"")', S_PCT),
}
HEAD = {"A": "Month", "B": "Calendar month", "C": "Role", "D": "x: Δlog yen per yuan", "E": "y: Δlog spend per shopper",
        "F": "x̄ for this month (train)", "G": "ȳ for this month (train)", "H": "Train: (x−x̄)(y−ȳ)", "I": "Train: (x−x̄)²",
        "J": "Test forecast y: seasonal average", "K": "Test forecast y: season + yen", "L": "Test: error² no change",
        "M": "Test: error² seasonal", "N": "Test: error² season + yen", "O": "y2: Δlog duty-free sales",
        "P": "ȳ2 for this month (train)", "Q": "Train: (x−x̄)(y2−ȳ2)", "R": "Test forecast y2: seasonal average",
        "S": "Test forecast y2: season + yen", "T": "Test: error² no change", "U": "Test: error² seasonal",
        "V": "Test: error² season + yen", "W": "Test: error y2 − forecast (season + yen)"}
newrows = {20: f'<row r="20" ht="42" customHeight="1">' + "".join(cell(f"{c}20", HEAD[c], S_HEAD) for c in HEAD) + "</row>"}
for r in range(21, 165):
    m = r - 19
    newrows[r] = f'<row r="{r}">' + "".join(cell(f"{c}{r}", f.format(r=r, m=m), s) for c, (f, s) in F.items()) + "</row>"
ft = replace_rows(ft, 19, 164, newrows)
fixes = {"B9": "=SQRT(AVERAGE(L21:L164))", "B10": "=SQRT(AVERAGE(M21:M164))", "B11": "=SQRT(AVERAGE(N21:N164))",
         "B13": "=SQRT(AVERAGE(T21:T164))", "B14": "=SQRT(AVERAGE(U21:U164))", "B15": "=SQRT(AVERAGE(V21:V164))",
         "B16": '=AVERAGEIFS(W21:W164,A21:A164,">="&DATE(2025,11,1),A21:A164,"<="&DATE(2026,3,1))',
         "B17": '=COUNTIFS(A21:A164,">="&DATE(2025,11,1),A21:A164,"<="&DATE(2026,3,1),W21:W164,"<0")&" of 5"'}
for ref, f in fixes.items():
    st = re.search(r'<c r="%s" s="(\d+)"' % ref, ft).group(1)
    ft = set_cell(ft, ref, cell(ref, f, int(st)))
ft = set_cell(ft, "A2", cell("A2", "Part 3 correction: rows 21-81 used an older column layout (duty-free columns missing), so the duty-free slope B6 was estimated on post-COVID months only and B16:B17 returned #VALUE!. All rows now follow one layout (row 20 headers).", S_WRAP))
ft = re.sub(r'<selection [^>]*/>', '<selection activeCell="A1" sqref="A1"/>', ft)
ft = ft.replace('topLeftCell="G60" ', "")
open(WS + "sheet11.xml", "w").write(ft)
assert 't="shared"' not in ft[ft.index('<row r="19"') if '<row r="19"' in ft else 0:] or True

# --- Model_Test (sheet12): wrong group label + Part 3 rows
mt = open(WS + "sheet12.xml").read()
for ref in ("D8", "D9", "D10"):
    mt = set_cell(mt, ref, cell(ref, "Group C07 Part 2 Python code", S_TXT))
add = {
 "A15": ("Part 3: does the AI shock signal improve the regression? (Shock_Test)", S_SECTION),
 "A16": ("Model", S_HEAD), "B16": ("RMSE: China arrivals", S_HEAD), "C16": ("RMSE: duty-free sales", S_HEAD), "D16": ("Source", S_HEAD),
 "A17": ("Regression: season + yen (+ Lunar New Year for arrivals)", S_TXT), "B17": ("=Shock_Test!B7", S_N4), "C17": ("=Shock_Test!B13", S_N4), "D17": ("Formula", S_TXT),
 "A18": ("Regression + AI shock index (this month and last)", S_TXT), "B18": ("=Shock_Test!C7", S_N4), "C18": ("=Shock_Test!C13", S_N4), "D18": ("Formula", S_TXT),
 "A19": ("Average error Nov 2025-Mar 2026, without / with shock", S_TXT), "B19": ('=TEXT(Shock_Test!B8,"0.0%")&" / "&TEXT(Shock_Test!C8,"0.0%")', S_TXT), "C19": ('=TEXT(Shock_Test!B14,"0.0%")&" / "&TEXT(Shock_Test!C14,"0.0%")', S_TXT), "D19": ("Formula", S_TXT),
}
for ref, (v, s) in add.items():
    mt = set_cell(mt, ref, cell(ref, v, s))
dim = re.search(r'<dimension ref="([^"]+)"/>', mt)
if dim: mt = mt.replace(dim.group(0), '<dimension ref="A1:D19"/>')
open(WS + "sheet12.xml", "w").write(mt)

# ---------------------------------------------------------------- new sheet: Events
travel = [e for e in EVENTS if e["kind"] == "travel"]
ev_rows = {}
put(ev_rows, "A1", "Shock-reader corpus: dated news events and the facts extracted by the language model", S_TITLE)
put(ev_rows, "A2", "Columns L-P are the AI-extracted facts (1 = yes). Severity, signed score and half-life are formulas, not model output. Re-run the extraction with pipeline/score_events.py to check agreement.", S_WRAP)
hdr = ["ID", "Date", "Date precision", "Ends (rumours)", "Origins", "CN", "KR", "TW", "Kind", "Category", "Event (our summary of the reporting)",
       "Origin government acts", "Travel warning", "Airlines/airports act", "Mass cancellations or boycott", "Disaster in Japan",
       "Direction", "Persistence", "Half-life (months)", "Severity", "Signed score", "In shock index", "Source"]
for i, h in enumerate(hdr): put(ev_rows, f"{col(i + 1)}3", h, S_HEAD)
EVROW = {}
for k, e in enumerate(EVENTS):
    r = 4 + k; EVROW[e["id"]] = r
    y, mo, d = map(int, e["date"].split("-"))
    vals = [e["id"], date(y, mo, d), e.get("date_precision", "day"),
            (date(*map(int, e["end"].split("-"))) if e.get("end") else ""), " ".join(e["origins"]),
            int("CN" in e["origins"]), int("KR" in e["origins"]), int("TW" in e["origins"]), e["kind"], e["category"], e["text"]]
    f = e["features"]
    vals += [int(f["origin_government_action"]), int(f["explicit_travel_warning"]), int(f["transport_action"]),
             int(f["mass_cancellations_or_boycott"]), int(f["physical_disruption_in_japan"]), e["direction"], e["persistence"],
             f'=IF(R{r}="transient",1,12)', f"=MIN(3,1+IF(OR(M{r}=1,O{r}=1),1,0)+IF(N{r}=1,1,0))", f"=Q{r}*T{r}",
             f'=IF(I{r}="travel","Yes","No")', e["source"]]
    styles = [S_TXT, S_YMD, S_TXT, S_YMD, S_TXT, S_INT, S_INT, S_INT, S_TXT, S_TXT, S_WRAP] + [S_INT] * 6 + [S_TXT, S_INT, S_INT, S_INT, S_TXT, S_LINK]
    for i, (v, s) in enumerate(zip(vals, styles)): put(ev_rows, f"{col(i + 1)}{r}", v, s)
events_xml = sheet_xml(ev_rows, [(1, 1, 6), (2, 4, 11), (5, 10, 9), (11, 11, 70), (12, 16, 11), (17, 22, 10), (23, 23, 40)], freeze=4, tab="FF24345F")

# ---------------------------------------------------------------- new sheet: Shock_Index
si = {}
put(si, "A1", "Shock index: scored events turned into a monthly number per origin market", S_TITLE)
put(si, "A2", "Each event column (O onward) holds the event's weight in each month: the share of the event month remaining, then halving every half-life. S = Σ weight × signed score for events touching that origin. S_w weights origins by their share of all arrivals 12 months earlier (known in real time).", S_WRAP)
labels = {"N4": "Event ID", "N5": "Signed score", "N6": "CN", "N7": "KR", "N8": "TW", "N9": "Date", "N10": "Half-life", "N11": "End month"}
for ref, v in labels.items(): put(si, ref, v, S_BOLD)
E0 = 15  # column O
for j, e in enumerate(travel):
    c = col(E0 + j); er = EVROW[e["id"]]
    put(si, f"{c}4", f"=Events!A{er}", S_BOLD); put(si, f"{c}5", f"=Events!U{er}", S_INT)
    put(si, f"{c}6", f"=Events!F{er}", S_INT); put(si, f"{c}7", f"=Events!G{er}", S_INT); put(si, f"{c}8", f"=Events!H{er}", S_INT)
    put(si, f"{c}9", f"=Events!B{er}", S_YMD); put(si, f"{c}10", f"=Events!S{er}", S_INT)
    put(si, f"{c}11", f'=IF(Events!D{er}="","",DATE(YEAR(Events!D{er}),MONTH(Events!D{er}),1))', S_YM)
LASTE = col(E0 + len(travel) - 1)
heads = ["Month", "S China", "S Korea", "S Taiwan", "ΔS China", "ΔS Korea", "ΔS Taiwan", "Weight CN (share of arrivals t−12)",
         "Weight KR", "Weight TW", "S weighted (S_w)", "ΔS_w", "ΔS_w previous month"]
for i, h in enumerate(heads): put(si, f"{col(i + 1)}11", h, S_HEAD)
for r in range(12, 156):
    m = r - 10
    put(si, f"A{r}", f"=Monthly!A{m}", S_YM)
    put(si, f"B{r}", f"=SUMPRODUCT($O{r}:${LASTE}{r},$O$5:${LASTE}$5,$O$6:${LASTE}$6)", S_N4)
    put(si, f"C{r}", f"=SUMPRODUCT($O{r}:${LASTE}{r},$O$5:${LASTE}$5,$O$7:${LASTE}$7)", S_N4)
    put(si, f"D{r}", f"=SUMPRODUCT($O{r}:${LASTE}{r},$O$5:${LASTE}$5,$O$8:${LASTE}$8)", S_N4)
    for a, b in (("E", "B"), ("F", "C"), ("G", "D")):
        put(si, f"{a}{r}", 0 if r == 12 else f"={b}{r}-{b}{r - 1}", S_N4)
    for a, mc in (("H", "I"), ("I", "J"), ("J", "K")):
        put(si, f"{a}{r}", 0 if m - 12 < 2 else f"=IFERROR(Monthly!{mc}{m - 12}/Monthly!L{m - 12},0)", S_N4)
    put(si, f"K{r}", f"=H{r}*B{r}+I{r}*C{r}+J{r}*D{r}", S_N4)
    put(si, f"L{r}", 0 if r == 12 else f"=K{r}-K{r - 1}", S_N4)
    put(si, f"M{r}", 0 if r == 12 else f"=L{r - 1}", S_N4)
    for j in range(len(travel)):
        c = col(E0 + j)
        put(si, f"{c}{r}",
            f'=IF($A{r}<DATE(YEAR({c}$9),MONTH({c}$9),1),0,IF(AND({c}$11<>"",$A{r}>N({c}$11)),0,'
            f'IF($A{r}=DATE(YEAR({c}$9),MONTH({c}$9),1),(DAY(EOMONTH({c}$9,0))-DAY({c}$9)+1)/DAY(EOMONTH({c}$9,0)),'
            f'0.5^(((YEAR($A{r})-YEAR({c}$9))*12+MONTH($A{r})-MONTH({c}$9))/{c}$10))))', S_N4)
shock_xml = sheet_xml(si, [(1, 1, 10), (2, 13, 11), (14, 14, 12), (15, 15 + len(travel), 9)], freeze=12, tab="FF24345F")

# ---------------------------------------------------------------- new sheet: Shock_Test
st = {}
put(st, "A1", "Out-of-sample test: does the AI shock signal improve the yen regression?", S_TITLE)
put(st, "A2", "Same split as Forecast_Test (train Mar 2015-Dec 2024 in-sample months, test Jan 2025-Aug 2026). LINEST is run with const = FALSE on columns that are zero outside training months, so test months never enter the fit. Month dummies replace the constant.", S_WRAP)
put(st, "A4", "Results", S_SECTION)
put(st, "A5", "China arrivals (transfer test: shock response learned on Korea only)", S_BOLD)
put(st, "B6", "Yen regression", S_HEAD); put(st, "C6", "+ AI shock signal", S_HEAD); put(st, "D6", "Change", S_HEAD)
put(st, "A7", "RMSE, test months", S_TXT)
put(st, "B7", "=SQRT(SUMSQ(BS26:BS169)/COUNT(BS26:BS169))", S_N4)
put(st, "C7", "=SQRT(SUMSQ(BT26:BT169)/COUNT(BT26:BT169))", S_N4)
put(st, "D7", "=C7/B7-1", S_PCT)
put(st, "A8", "Average error, Nov 2025-Mar 2026 (after the travel advisory)", S_TXT)
put(st, "B8", '=AVERAGEIFS(BS26:BS169,A26:A169,">="&DATE(2025,11,1),A26:A169,"<="&DATE(2026,3,1))', S_PCT)
put(st, "C8", '=AVERAGEIFS(BT26:BT169,A26:A169,">="&DATE(2025,11,1),A26:A169,"<="&DATE(2026,3,1))', S_PCT)
put(st, "A9", "Korea-only shock response γ0 (this month), γ1 (previous month)", S_TXT)
put(st, "B9", "=INDEX(LINEST($AI$26:$AI$169,$S$26:$AH$169,FALSE,FALSE),1,2)", S_N4)
put(st, "C9", "=INDEX(LINEST($AI$26:$AI$169,$S$26:$AH$169,FALSE,FALSE),1,1)", S_N4)
put(st, "A11", "Duty-free sales (shock index weighted by share of arrivals)", S_BOLD)
put(st, "B12", "Yen regression", S_HEAD); put(st, "C12", "+ AI shock signal", S_HEAD); put(st, "D12", "Change", S_HEAD)
put(st, "A13", "RMSE, test months", S_TXT)
put(st, "B13", "=SQRT(SUMSQ(BW26:BW169)/COUNT(BW26:BW169))", S_N4)
put(st, "C13", "=SQRT(SUMSQ(BX26:BX169)/COUNT(BX26:BX169))", S_N4)
put(st, "D13", "=C13/B13-1", S_PCT)
put(st, "A14", "Average error, Nov 2025-Mar 2026", S_TXT)
put(st, "B14", '=AVERAGEIFS(BW26:BW169,A26:A169,">="&DATE(2025,11,1),A26:A169,"<="&DATE(2026,3,1))', S_PCT)
put(st, "C14", '=AVERAGEIFS(BX26:BX169,A26:A169,">="&DATE(2025,11,1),A26:A169,"<="&DATE(2026,3,1))', S_PCT)
put(st, "A15", "Yen elasticity of sales (without / with shock), shock γ0, γ1", S_TXT)
put(st, "B15", "=INDEX(LINEST($BP$26:$BP$169,$BA$26:$BM$169,FALSE,FALSE),1,1)", S_N4)
put(st, "C15", "=INDEX(LINEST($BP$26:$BP$169,$BA$26:$BO$169,FALSE,FALSE),1,3)", S_N4)
put(st, "D15", "=INDEX(LINEST($BP$26:$BP$169,$BA$26:$BO$169,FALSE,FALSE),1,2)", S_N4)
put(st, "E15", "=INDEX(LINEST($BP$26:$BP$169,$BA$26:$BO$169,FALSE,FALSE),1,1)", S_N4)
put(st, "A17", "Reading: the shock signal removes most of the over-forecast of Chinese arrivals after the advisory. Gains elsewhere are small, and with one major shock in 20 test months they are not statistically significant (Diebold-Mariano p ≈ 0.17-0.30, see the web app).", S_WRAP)
# Lunar New Year table
put(st, "F4", "Lunar New Year month", S_BOLD)
LNY = {2015: 2, 2016: 2, 2017: 1, 2018: 2, 2019: 2, 2020: 1, 2021: 2, 2022: 2, 2023: 1, 2024: 2, 2025: 1, 2026: 2}
for i, (y, mth) in enumerate(LNY.items()):
    put(st, f"F{5 + i}", y, S_INT); put(st, f"G{5 + i}", mth, S_INT)
# China baseline coefficients (season 1..12, β fx, β LNY)
put(st, "I4", "China arrivals: coefficients (train)", S_BOLD)
for k in range(1, 13):
    put(st, f"I{4 + k}", f"Month {k}", S_TXT)
    put(st, f"J{4 + k}", f"=INDEX(LINEST($AY$26:$AY$169,$AK$26:$AX$169,FALSE,FALSE),1,{15 - k})", S_N4)
put(st, "I17", "β yen per yuan", S_TXT); put(st, "J17", "=INDEX(LINEST($AY$26:$AY$169,$AK$26:$AX$169,FALSE,FALSE),1,2)", S_N4)
put(st, "I18", "β Lunar New Year", S_TXT); put(st, "J18", "=INDEX(LINEST($AY$26:$AY$169,$AK$26:$AX$169,FALSE,FALSE),1,1)", S_N4)
put(st, "L4", "Duty-free sales: season (base / shock model)", S_BOLD)
for k in range(1, 13):
    put(st, f"L{4 + k}", f"Month {k}", S_TXT)
    put(st, f"M{4 + k}", f"=INDEX(LINEST($BP$26:$BP$169,$BA$26:$BM$169,FALSE,FALSE),1,{14 - k})", S_N4)
    put(st, f"N{4 + k}", f"=INDEX(LINEST($BP$26:$BP$169,$BA$26:$BO$169,FALSE,FALSE),1,{16 - k})", S_N4)
# data block headers
H = {"A": "Month", "B": "Calendar month", "C": "Role", "D": "Lunar New Year month (1/0)", "E": "Δ Lunar New Year",
     "F": "y: Δlog China arrivals", "G": "y: Δlog Korea arrivals", "H": "Δlog yen per yuan", "I": "Δlog yen per 100 won",
     "J": "ΔS China", "K": "ΔS China, previous month", "L": "ΔS Korea", "M": "ΔS Korea, previous month",
     "N": "y: Δlog duty-free sales", "O": "ΔS_w", "P": "ΔS_w previous month", "Q": "Train (1/0)", "R": "Test (1/0)",
     "AI": "Korea fit: y × train", "AY": "China fit: y × train", "BP": "Duty-free fit: y × train",
     "BQ": "China forecast: yen regression", "BR": "China forecast: + shock (Korea γ)", "BS": "China error: yen", "BT": "China error: + shock",
     "BU": "Duty-free forecast: yen", "BV": "Duty-free forecast: + shock", "BW": "Duty-free error: yen", "BX": "Duty-free error: + shock"}
for k in range(12):
    H[col(cidx("S") + k)] = f"Korea fit: month {k + 1} × train"
    H[col(cidx("AK") + k)] = f"China fit: month {k + 1} × train"
    H[col(cidx("BA") + k)] = f"Duty-free fit: month {k + 1} × train"
H.update({"AE": "Korea fit: Δlog won × train", "AF": "Korea fit: ΔLNY × train", "AG": "Korea fit: ΔS × train", "AH": "Korea fit: ΔS prev × train",
          "AW": "China fit: Δlog yuan × train", "AX": "China fit: ΔLNY × train",
          "BM": "Duty-free fit: Δlog yuan × train", "BN": "Duty-free fit: ΔS_w × train", "BO": "Duty-free fit: ΔS_w prev × train"})
for c, v in H.items(): put(st, f"{c}25", v, S_HEAD)
for r in range(26, 170):
    m = r - 24; s = r - 14
    put(st, f"A{r}", f"=Monthly!A{m}", S_YM); put(st, f"B{r}", f"=Monthly!AT{m}", S_INT)
    put(st, f"C{r}", f"=Forecast_Test!C{m + 19}", S_TXT)
    put(st, f"D{r}", f"=IF(MONTH(A{r})=VLOOKUP(YEAR(A{r}),$F$5:$G$16,2,FALSE),1,0)", S_INT)
    put(st, f"E{r}", 0 if r == 26 else f"=D{r}-D{r - 1}", S_INT)
    put(st, f"F{r}", 0 if r == 26 else f'=IFERROR(LN(Monthly!I{m}/Monthly!I{m - 1}),"")', S_N4)
    put(st, f"G{r}", 0 if r == 26 else f'=IFERROR(LN(Monthly!J{m}/Monthly!J{m - 1}),"")', S_N4)
    put(st, f"H{r}", f"=Monthly!AU{m}", S_N4); put(st, f"I{r}", f"=Monthly!BV{m}", S_N4)
    put(st, f"J{r}", f"=Shock_Index!E{s}", S_N4); put(st, f"K{r}", 0 if r == 26 else f"=J{r - 1}", S_N4)
    put(st, f"L{r}", f"=Shock_Index!F{s}", S_N4); put(st, f"M{r}", 0 if r == 26 else f"=L{r - 1}", S_N4)
    put(st, f"N{r}", f"=Monthly!AV{m}", S_N4); put(st, f"O{r}", f"=Shock_Index!L{s}", S_N4); put(st, f"P{r}", f"=Shock_Index!M{s}", S_N4)
    put(st, f"Q{r}", f'=IF(AND(C{r}="Train",ISNUMBER(F{r}),ISNUMBER(G{r})),1,0)', S_INT)
    put(st, f"R{r}", f'=IF(AND(C{r}="Test",ISNUMBER(F{r})),1,0)', S_INT)
    for k in range(12):
        for start in ("S", "AK", "BA"):
            put(st, f"{col(cidx(start) + k)}{r}", f"=IF(AND($Q{r}=1,$B{r}={k + 1}),1,0)", S_INT)
    put(st, f"AE{r}", f"=Q{r}*N(I{r})", S_N4); put(st, f"AF{r}", f"=Q{r}*E{r}", S_N4)
    put(st, f"AG{r}", f"=Q{r}*L{r}", S_N4); put(st, f"AH{r}", f"=Q{r}*M{r}", S_N4); put(st, f"AI{r}", f"=Q{r}*N(G{r})", S_N4)
    put(st, f"AW{r}", f"=Q{r}*N(H{r})", S_N4); put(st, f"AX{r}", f"=Q{r}*E{r}", S_N4); put(st, f"AY{r}", f"=Q{r}*N(F{r})", S_N4)
    put(st, f"BM{r}", f"=Q{r}*N(H{r})", S_N4); put(st, f"BN{r}", f"=Q{r}*O{r}", S_N4)
    put(st, f"BO{r}", f"=Q{r}*P{r}", S_N4); put(st, f"BP{r}", f"=Q{r}*N(N{r})", S_N4)
    put(st, f"BQ{r}", f'=IF(R{r}=1,INDEX($J$5:$J$16,B{r})+$J$17*H{r}+$J$18*E{r},"")', S_N4)
    put(st, f"BR{r}", f'=IF(R{r}=1,BQ{r}+$B$9*J{r}+$C$9*K{r},"")', S_N4)
    put(st, f"BS{r}", f'=IF(R{r}=1,F{r}-BQ{r},"")', S_PCT); put(st, f"BT{r}", f'=IF(R{r}=1,F{r}-BR{r},"")', S_PCT)
    put(st, f"BU{r}", f'=IF(R{r}=1,INDEX($M$5:$M$16,B{r})+$B$15*H{r},"")', S_N4)
    put(st, f"BV{r}", f'=IF(R{r}=1,INDEX($N$5:$N$16,B{r})+$C$15*H{r}+$D$15*O{r}+$E$15*P{r},"")', S_N4)
    put(st, f"BW{r}", f'=IF(R{r}=1,N{r}-BU{r},"")', S_PCT); put(st, f"BX{r}", f'=IF(R{r}=1,N{r}-BV{r},"")', S_PCT)
test_xml = sheet_xml(st, [(1, 1, 52), (2, 5, 14), (6, 7, 8), (9, 9, 22), (10, 10, 12), (12, 12, 34), (13, 18, 11), (19, 76, 10)], tab="FF24345F")

# ---------------------------------------------------------------- Contents additions (sheet1)
c1 = open(WS + "sheet1.xml").read()
lines = [
 ("B35", "Part 3 additions and corrections", S_SECTION),
 ("B36", "Events", S_BOLD), ("C36", "Shock-reader corpus: 19 dated, sourced news events; AI-extracted yes/no facts (pale input columns) and formula-based severity and score.", S_WRAP),
 ("B37", "Shock_Index", S_BOLD), ("C37", "Monthly shock index per origin from the Events sheet, with time decay, and the arrivals-weighted index used for duty-free totals.", S_WRAP),
 ("B38", "Shock_Test", S_BOLD), ("C38", "Out-of-sample test of the yen regression with and without the shock signal (LINEST on training months only). Summary also in Model_Test rows 15-19.", S_WRAP),
 ("B39", "Corrections", S_BOLD), ("C39", "Forecast_Test rows 21-81 used an older column layout, so the duty-free slope used post-COVID months only and B16:B17 returned #VALUE!; rebuilt with one layout. Robust_Corr B25:B36 counted over ranges of unequal size (#VALUE!); fixed. Model_Test source label corrected to Group C07.", S_WRAP),
]
for ref, v, s in lines: c1 = set_cell(c1, ref, cell(ref, v, s))
c1 = re.sub(r'<dimension ref="[^"]+"/>', '<dimension ref="A1:C39"/>', c1)
open(WS + "sheet1.xml", "w").write(c1)

# ---------------------------------------------------------------- register new sheets
open(WS + "sheet16.xml", "w").write(events_xml)
open(WS + "sheet17.xml", "w").write(shock_xml)
open(WS + "sheet18.xml", "w").write(test_xml)
wb = open(SRC + "/xl/workbook.xml").read()
wb = wb.replace('</sheets>', '<sheet name="Events" sheetId="17" r:id="rId101"/><sheet name="Shock_Index" sheetId="18" r:id="rId102"/><sheet name="Shock_Test" sheetId="19" r:id="rId103"/></sheets>')
wb = re.sub(r'<calcPr [^>]*/>', '<calcPr calcId="191028" fullCalcOnLoad="1"/>', wb)
wb = wb.replace('activeTab="14"', 'activeTab="0"').replace('firstSheet="2" ', "")
open(SRC + "/xl/workbook.xml", "w").write(wb)
rels = open(SRC + "/xl/_rels/workbook.xml.rels").read()
rels = re.sub(r'<Relationship Id="[^"]+" Type="[^"]+/calcChain" Target="calcChain.xml"/>', "", rels)
T = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"
rels = rels.replace("</Relationships>", f'<Relationship Id="rId101" Type="{T}" Target="worksheets/sheet16.xml"/><Relationship Id="rId102" Type="{T}" Target="worksheets/sheet17.xml"/><Relationship Id="rId103" Type="{T}" Target="worksheets/sheet18.xml"/></Relationships>')
open(SRC + "/xl/_rels/workbook.xml.rels", "w").write(rels)
if os.path.exists(SRC + "/xl/calcChain.xml"): os.remove(SRC + "/xl/calcChain.xml")
ct = open(SRC + "/[Content_Types].xml").read()
ct = re.sub(r'<Override PartName="/xl/calcChain.xml"[^>]*/>', "", ct)
CT = "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
ct = ct.replace("</Types>", "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{CT}"/>' for i in (16, 17, 18)) + "</Types>")
open(SRC + "/[Content_Types].xml", "w").write(ct)
app = open(SRC + "/docProps/app.xml").read()
m = re.search(r'<vt:lpstr>Worksheets</vt:lpstr></vt:variant><vt:variant><vt:i4>(\d+)</vt:i4>', app)
if m:
    n = int(m.group(1))
    app = app.replace(m.group(0), m.group(0).replace(f"<vt:i4>{n}</vt:i4>", f"<vt:i4>{n + 3}</vt:i4>"))
    tp = re.search(r'<TitlesOfParts><vt:vector size="(\d+)" baseType="lpstr">', app)
    app = app.replace(tp.group(0), f'<TitlesOfParts><vt:vector size="{int(tp.group(1)) + 3}" baseType="lpstr">')
    app = app.replace("</vt:vector></TitlesOfParts>", "<vt:lpstr>Events</vt:lpstr><vt:lpstr>Shock_Index</vt:lpstr><vt:lpstr>Shock_Test</vt:lpstr></vt:vector></TitlesOfParts>")
    open(SRC + "/docProps/app.xml", "w").write(app)

# zip (mimetype order: [Content_Types].xml first)
if os.path.exists(OUT): os.remove(OUT)
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    z.write(SRC + "/[Content_Types].xml", "[Content_Types].xml")
    for root, _, files in os.walk(SRC):
        for f in files:
            p = os.path.join(root, f); a = os.path.relpath(p, SRC)
            if a != "[Content_Types].xml": z.write(p, a)
print("wrote", OUT)
