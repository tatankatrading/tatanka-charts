'use strict';
/* CSV files made in the browser (the chart's bars, the journal's trades, the alert log): one place for the format.
   Csv.text(header, rows): RFC 4180 (comma, CRLF, a cell with a comma, a quote or a line break in quotes, its quotes doubled).
   A number goes as it is, null, undefined and NaN as an empty cell. Text a spreadsheet would run as a formula (it starts
   with = + - @, a tab or a line break, and is not a plain number) gets an apostrophe in front, so a name or a note from
   anywhere can't run anything there.
   Csv.save(name, header, rows): the file, with a UTF-8 byte order mark (Excel reads the accents then). */
const Csv = (() => {
  const NUMBER = /^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/;
  function cell(v) {
    if (v == null) return '';
    if (typeof v === 'number') return Number.isFinite(v) ? String(v) : '';
    let s = String(v);
    if (/^[=+\-@\t\r\n]/.test(s) && !NUMBER.test(s)) s = `'${s}`;
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  }
  const line = (cells) => cells.map(cell).join(',');
  const text = (header, rows) => [header, ...rows].map(line).join('\r\n') + '\r\n';
  // A name Windows, macOS and phones all take
  const fileName = (name) => `${String(name).replace(/\.csv$/i, '').replace(/[\\/:*?"<>|\u0000-\u001f]/g, '-').replace(/[. ]+$/, '').slice(0, 120) || 'export'}.csv`;
  function save(name, header, rows) {
    const a = document.createElement('a'), url = URL.createObjectURL(new Blob(['\ufeff', text(header, rows)], { type: 'text/csv;charset=utf-8' }));
    a.href = url; a.download = fileName(name);
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60_000);   // later: some browsers read it after the click returns
  }
  return { cell, line, text, fileName, save };
})();
if (typeof module !== 'undefined') module.exports = Csv;
