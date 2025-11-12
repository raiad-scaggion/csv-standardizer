import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import csv
from datetime import datetime
import os
import re
from typing import List, Tuple, Optional

# ---------------------------
# Utility: Encoding handling
# ---------------------------

def smart_open_read(path: str):
    """Try UTF-8 (with/without BOM) then cp1252. Return (file_obj, encoding)."""
    encodings = ["utf-8", "utf-8-sig", "cp1252", "latin1"]
    last_err = None
    for enc in encodings:
        try:
            f = open(path, "r", encoding=enc, newline="")
            # Try read a small piece to validate
            f.peek = f.read(1024)
            f.seek(0)
            return f, enc
        except Exception as e:
            last_err = e
    raise last_err

# ---------------------------
# Delimiter detection
# ---------------------------

POSSIBLE_DELIMS = [",", ";", "\t", "|"]


def sniff_delimiter(sample: str) -> Optional[str]:
    # Prefer csv.Sniffer but fall back to simple count logic
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="",)
        if getattr(dialect, 'delimiter', None):
            return dialect.delimiter
    except Exception:
        pass
    # fallback: choose delimiter with highest count on first non-empty line
    lines = [l for l in sample.splitlines() if l.strip()][:5]
    if not lines:
        return None
    best = None
    bestc = -1
    for d in POSSIBLE_DELIMS:
        c = sum(l.count(d) for l in lines)
        if c > bestc:
            best, bestc = d, c
    return best if bestc > 0 else None

# ---------------------------
# Date normalization
# ---------------------------

COMMON_DATE_FORMATS = [
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%m-%d-%Y",
    "%d.%m.%Y",
    "%Y.%m.%d",
    "%y-%m-%d",
    "%d/%m/%y",
    "%m/%d/%y",
    "%Y%m%d",
    "%d %b %Y",
    "%d %B %Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%Y-%m-%d %H:%M:%S",
    "%Y/%m/%d %H:%M:%S",
    "%d/%m/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%S.%f",
]

ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def to_iso_date(value: str) -> str:
    if value is None:
        return ""
    s = str(value).strip()
    if not s or s.lower() in ("nan", "none", "null"):
        return ""

    # quick pass: already YYYY-MM-DD
    if ISO_DATE_RE.match(s):
        return s

    # Remove timezone or time portion heuristically when using fromisoformat
    try:
        # Handle many ISO-like strings including tz and fractional seconds
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d")
    except Exception:
        pass

    # Try known formats
    for fmt in COMMON_DATE_FORMATS:
        try:
            dt = datetime.strptime(s, fmt)
            return dt.strftime("%Y-%m-%d")
        except Exception:
            continue

    # Last-resort regex for dd/mm/yy or yy-mm-dd with noise
    m = re.search(r"(\d{1,4})[\-/ .](\d{1,2})[\-/ .](\d{1,4})", s)
    if m:
        a, b, c = m.groups()
        # Heuristic: if first is 4-digit -> Y M D; if last is 4-digit -> D M Y
        if len(a) == 4:
            y, mth, d = int(a), int(b), int(c)
        elif len(c) == 4:
            # decide between D/M/Y or M/D/Y: if b>12, then it's D/M/Y
            if int(b) > 12:
                d, mth, y = int(a), int(b), int(c)
            else:
                # ambiguous: assume D/M/Y for LATAM/EU
                d, mth, y = int(a), int(b), int(c)
        else:
            # fallback assume Y M D
            y, mth, d = int(a), int(b), int(c)
        try:
            dt = datetime(year=y, month=mth, day=d)
            return dt.strftime("%Y-%m-%d")
        except Exception:
            pass

    # Could not parse; return original trimmed
    return s

# ---------------------------
# Currency normalization
# ---------------------------

CURRENCY_ALLOWED = set("0123456789-.,")


def clean_currency(value: str) -> str:
    if value is None:
        return ""
    s = str(value).strip()
    if not s or s.lower() in ("nan", "none", "null"):
        return ""

    # Remove currency symbols and spaces; keep digits, comma, dot, minus
    s = ''.join(ch for ch in s if ch in CURRENCY_ALLOWED)
    if not s:
        return ""

    # If both comma and dot exist -> take the rightmost as decimal, others thousands
    has_comma = ',' in s
    has_dot = '.' in s
    if has_comma and has_dot:
        last_pos = max(s.rfind(','), s.rfind('.'))
        dec_char = s[last_pos]
        int_part = re.sub(r"[.,]", "", s[:last_pos])
        frac_part = re.sub(r"[.,]", "", s[last_pos+1:])
        s = ("-" if '-' in s and not int_part.startswith('-') else "") + int_part + "." + frac_part
        return s
    elif has_comma and not has_dot:
        # assume comma is decimal
        s = s.replace('.', '')  # stray thousands with dot
        s = s.replace(',', '.')
        return s
    else:
        # only dot or just digits; remove stray commas
        s = s.replace(',', '')
        return s

# ---------------------------
# GUI Application
# ---------------------------

class CSVStandardizerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("CSV Standardizer – ISO Dates & Currency")
        self.geometry("1050x720")

        self.input_path: Optional[str] = None
        self.input_encoding: Optional[str] = None
        self.input_delim: Optional[str] = None
        self.df_preview: List[List[str]] = []  # store first N rows raw
        self.headers: List[str] = []
        self.date_cols_var = {}  # header -> tk.BooleanVar
        self.curr_cols_var = {}  # header -> tk.BooleanVar

        self._build_ui()

    # ----------------------- UI Layout -----------------------
    def _build_ui(self):
        # Top controls frame
        top = ttk.Frame(self, padding=10)
        top.pack(side=tk.TOP, fill=tk.X)

        self.btn_import = ttk.Button(top, text="Import file", command=self.on_import)
        self.btn_import.pack(side=tk.LEFT)

        ttk.Label(top, text="Delimiter:").pack(side=tk.LEFT, padx=(15, 5))
        self.delim_choice = tk.StringVar(value="auto")
        delim_menu = ttk.Combobox(top, textvariable=self.delim_choice, state="readonly",
                                   values=["auto", ",", ";", "\\t (tab)", "|"])
        delim_menu.pack(side=tk.LEFT)

        ttk.Label(top, text="Output delimiter:").pack(side=tk.LEFT, padx=(15, 5))
        self.output_delim_choice = tk.StringVar(value="same as input")
        out_menu = ttk.Combobox(top, textvariable=self.output_delim_choice, state="readonly",
                                 values=["same as input", ",", ";", "\\t (tab)", "|"])
        out_menu.pack(side=tk.LEFT)

        self.btn_export = ttk.Button(top, text="Export cleaned…", command=self.on_export, state=tk.DISABLED)
        self.btn_export.pack(side=tk.RIGHT)

        # Middle: column selection
        mid = ttk.LabelFrame(self, text="Column Types (tick what to normalize)", padding=10)
        mid.pack(side=tk.TOP, fill=tk.X, padx=10, pady=10)

        self.cols_container = ttk.Frame(mid)
        self.cols_container.pack(fill=tk.X)

        # Bottom: previews
        bottom = ttk.Panedwindow(self, orient=tk.HORIZONTAL)
        bottom.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0,10))

        self.preview_in = self._build_preview_table(bottom, label="Preview: Original (first 20 rows)")
        self.preview_out = self._build_preview_table(bottom, label="Preview: Standardized (first 20 rows)")
        bottom.add(self.preview_in["frame"], weight=1)
        bottom.add(self.preview_out["frame"], weight=1)

        # Log box
        log_frame = ttk.LabelFrame(self, text="Logs", padding=5)
        log_frame.pack(fill=tk.BOTH, expand=False, padx=10, pady=(0,10))
        self.log = tk.Text(log_frame, height=6)
        self.log.pack(fill=tk.BOTH, expand=True)

    def _build_preview_table(self, parent, label: str):
        frame = ttk.Frame(parent)
        ttk.Label(frame, text=label, font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=5, pady=5)
        columns = []  # will set later
        tree = ttk.Treeview(frame, columns=columns, show="headings", height=18)
        vsb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        return {"frame": frame, "tree": tree}

    def logln(self, msg: str):
        self.log.insert(tk.END, msg + "\n")
        self.log.see(tk.END)

    # ----------------------- Import flow -----------------------
    def on_import(self):
        path = filedialog.askopenfilename(title="Select CSV/TSV file", filetypes=[
            ("CSV/TSV files", "*.csv *.tsv *.*"),
            ("All files", "*.*")
        ])
        if not path:
            return
        self.input_path = path
        self.logln(f"Selected file: {path}")
        try:
            f, enc = smart_open_read(path)
            self.input_encoding = enc
            sample = f.read(4096)
            f.seek(0)
        except Exception as e:
            messagebox.showerror("Open error", f"Could not open file:\n{e}")
            return

        chosen = self.delim_choice.get()
        if chosen == "auto":
            delim = sniff_delimiter(sample) or ","
            self.logln(f"Auto-detected delimiter: {repr(delim)} (encoding {enc})")
        else:
            delim = "\t" if chosen.startswith("\\t") else chosen
            self.logln(f"Using user-selected delimiter: {repr(delim)} (encoding {enc})")
        self.input_delim = delim

        # Read first 20 rows for preview + headers
        try:
            reader = csv.reader(f, delimiter=delim)
            rows = []
            headers = next(reader, None)
            if headers is None:
                raise ValueError("Empty file or missing headers.")
            for i, row in enumerate(reader):
                rows.append(row)
                if i >= 19:
                    break
            f.close()
        except Exception as e:
            messagebox.showerror("Read error", f"Could not read CSV:\n{e}")
            return

        self.headers = headers
        self.df_preview = rows
        self._populate_previews(original=True)
        self._build_column_checkboxes(headers, rows)
        self.btn_export.config(state=tk.NORMAL)

    def _populate_previews(self, original: bool = True, standardized_rows: Optional[List[List[str]]] = None):
        # Decide tree to fill
        tree = self.preview_in["tree"] if original else self.preview_out["tree"]
        # Clear current columns and rows
        for col in tree["columns"]:
            tree.heading(col, text="")
            tree.column(col, width=100)
        tree.delete(*tree.get_children())

        # Set new columns
        cols = [f"c{i}" for i in range(len(self.headers))]
        tree["columns"] = cols
        for i, h in enumerate(self.headers):
            tree.heading(cols[i], text=h)
            tree.column(cols[i], width=max(80, min(240, len(h)*10)))

        # Insert rows
        data = self.df_preview if original else (standardized_rows or [])
        for row in data:
            # pad/truncate to headers length to avoid errors
            r = (row + [""]*len(self.headers))[:len(self.headers)]
            tree.insert("", tk.END, values=r)

    def _build_column_checkboxes(self, headers: List[str], rows: List[List[str]]):
        # Clear previous
        for w in self.cols_container.winfo_children():
            w.destroy()

        # Heuristic auto-suggest
        sample_col_values = list(zip(*([self.headers] + rows))) if rows else []
        suggested_dates = set()
        suggested_currs = set()
        for idx, col in enumerate(headers):
            # collect a few samples
            samples = [r[idx] for r in rows[:20] if idx < len(r)]
            name_l = (col or "").lower()
            if any(k in name_l for k in ["date", "data", "purchased", "updated", "created", "time"]):
                suggested_dates.add(col)
            if any(k in name_l for k in ["amount", "price", "valor", "total", "subtotal", "tax", "fee"]):
                suggested_currs.add(col)
            # look at values
            if any(re.search(r"\d{4}-\d{2}-\d{2}|\d{1,2}[\-/]\d{1,2}[\-/]\d{2,4}", str(v) or "") for v in samples):
                suggested_dates.add(col)
            if any(re.search(r"[\d][.,][\d]{2}$|^[\-]?[\d]{1,3}([.,][\d]{3})*[.,][\d]{2}$", str(v) or "") for v in samples):
                suggested_currs.add(col)

        # Build two columns of checkboxes
        left = ttk.Frame(self.cols_container)
        right = ttk.Frame(self.cols_container)
        left.pack(side=tk.LEFT, fill=tk.X, expand=True)
        right.pack(side=tk.LEFT, fill=tk.X, expand=True)

        ttk.Label(left, text="Date columns (to YYYY-MM-DD)", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(right, text="Currency columns (to 1234.56)", font=("Segoe UI", 10, "bold")).pack(anchor="w")

        self.date_cols_var.clear()
        self.curr_cols_var.clear()

        for i, h in enumerate(headers):
            v1 = tk.BooleanVar(value=h in suggested_dates)
            v2 = tk.BooleanVar(value=h in suggested_currs)
            self.date_cols_var[h] = v1
            self.curr_cols_var[h] = v2
            ttk.Checkbutton(left, text=h, variable=v1).pack(anchor="w")
            ttk.Checkbutton(right, text=h, variable=v2).pack(anchor="w")

        # Apply-now button
        actions = ttk.Frame(self.cols_container)
        actions.pack(fill=tk.X, pady=(8,0))
        ttk.Button(actions, text="Preview standardized", command=self.preview_standardized).pack(side=tk.LEFT)

    # ----------------------- Standardization -----------------------
    def preview_standardized(self):
        if not self.headers:
            return
        date_idxs = {i for i, h in enumerate(self.headers) if self.date_cols_var.get(h, tk.BooleanVar()).get()}
        curr_idxs = {i for i, h in enumerate(self.headers) if self.curr_cols_var.get(h, tk.BooleanVar()).get()}

        out_rows = []
        for row in self.df_preview:
            row = (row + [""]*len(self.headers))[:len(self.headers)]
            new = []
            for i, v in enumerate(row):
                if i in date_idxs:
                    new.append(to_iso_date(v))
                elif i in curr_idxs:
                    new.append(clean_currency(v))
                else:
                    new.append(v)
            out_rows.append(new)
        self._populate_previews(original=False, standardized_rows=out_rows)
        self.logln("Preview updated with standardized values.")

    def _resolve_output_delim(self) -> str:
        choice = self.output_delim_choice.get()
        if choice == "same as input":
            return self.input_delim or ","
        return "\t" if choice.startswith("\\t") else choice

    def on_export(self):
        if not self.input_path or not self.headers:
            return
        # Choose save path
        base = os.path.splitext(os.path.basename(self.input_path))[0]
        save_path = filedialog.asksaveasfilename(
            title="Save cleaned file",
            defaultextension=".csv",
            initialfile=f"{base}__cleaned.csv",
            filetypes=[("CSV", "*.csv"), ("All files", "*.*")]
        )
        if not save_path:
            return

        date_idxs = {i for i, h in enumerate(self.headers) if self.date_cols_var.get(h, tk.BooleanVar()).get()}
        curr_idxs = {i for i, h in enumerate(self.headers) if self.curr_cols_var.get(h, tk.BooleanVar()).get()}
        out_delim = self._resolve_output_delim()

        # Stream read -> write
        try:
            f_in, enc = smart_open_read(self.input_path)
            reader = csv.reader(f_in, delimiter=self.input_delim or ",")
            headers = next(reader)
            f_out = open(save_path, "w", encoding="utf-8", newline="")
            writer = csv.writer(f_out, delimiter=out_delim)
            writer.writerow(headers)

            bad_dates = 0
            bad_curr = 0

            for row in reader:
                row = (row + [""]*len(headers))[:len(headers)]
                new = []
                for i, v in enumerate(row):
                    if i in date_idxs:
                        nv = to_iso_date(v)
                        new.append(nv)
                        if nv and not ISO_DATE_RE.match(nv):
                            bad_dates += 1
                    elif i in curr_idxs:
                        nv = clean_currency(v)
                        new.append(nv)
                        if nv and not re.match(r"^-?\d+(?:\.\d+)?$", nv):
                            bad_curr += 1
                    else:
                        new.append(v)
                writer.writerow(new)

            f_in.close()
            f_out.close()
            self.logln(f"Exported cleaned file to: {save_path}")
            if bad_dates or bad_curr:
                self.logln(f"Warnings: {bad_dates} rows with unusual date outputs; {bad_curr} rows with unusual currency outputs.")
            messagebox.showinfo("Done", f"Cleaned file saved to:\n{save_path}")
        except Exception as e:
            messagebox.showerror("Export error", f"Failed to write cleaned file:\n{e}")


if __name__ == "__main__":
    app = CSVStandardizerApp()
    app.mainloop()
