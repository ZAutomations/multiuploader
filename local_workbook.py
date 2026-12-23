"""Small worksheet adapter backed by an XLSX file; reopen per operation.

Atomic writes preserve the last good file. SQLite retains results if Excel locks it.
"""
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils.cell import range_boundaries
from gspread.exceptions import WorksheetNotFound

UPLOAD_RESET_FIELDS = (
    'yt_video_url', 'youtube_id', 'upload_time', 'schedual_time', 'status',
    'thumbnail_status', 'error',
)


def reset_upload_columns(path):
    book = LocalWorkbook(path, defer_open=True)
    if not book.path.is_file():
        raise FileNotFoundError(book.path)

    def find_values(workbook):
        cells = []
        for sheet in workbook.worksheets:
            if sheet.title.casefold() in {'videos', 'instructions', 'sample', 'upload limits'}:
                continue
            headers = {str(cell.value).strip().casefold(): cell.column for cell in sheet[1]}
            if not {'video_id', 'youtube_id', 'upload_time', 'schedual_time', 'status'}.issubset(headers):
                continue
            for field in UPLOAD_RESET_FIELDS:
                if field not in headers:
                    continue
                column = headers[field]
                for row in sheet.iter_rows(min_row=2, min_col=column, max_col=column):
                    if row[0].value not in (None, ''):
                        cells.append(row[0])
        return cells

    with book.batch():
        cells = book.operation(find_values)
        if cells:
            def clear_values(workbook):
                for cell in cells:
                    cell.value = None

            book.operation(clear_values, write=True)
    return len(cells)


class LocalWorkbook:
    def __init__(self, path, *, defer_open=False):
        self.path=Path(path).expanduser().resolve()
        if self.path.suffix.lower() != '.xlsx':
            raise ValueError('Choose an .xlsx workbook')
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self._batch_workbook = None
        self._batch_dirty = False
        if defer_open:
            return
        if not self.path.exists():
            self.operation(lambda wb: None, write=True)
        else:
            self.operation(lambda wb: None)

    def operation(self, action, write=False):
        if self._batch_workbook is not None:
            result = action(self._batch_workbook)
            self._batch_dirty |= write
            return result
        before=self.path.stat().st_mtime_ns if self.path.exists() else None
        wb=load_workbook(self.path) if before is not None else Workbook()
        if before is None: wb.active.title='Videos'
        try:
            result=action(wb)
            if write:
                self._save(wb, before)
            return result
        finally:
            wb.close()

    def _save(self, workbook, before):
        fd, temp = tempfile.mkstemp(prefix='.uploader-', suffix='.xlsx', dir=self.path.parent)
        os.close(fd)
        try:
            workbook.save(temp)
            current = self.path.stat().st_mtime_ns if self.path.exists() else None
            if current != before:
                raise RuntimeError('Workbook changed while saving; sync again to preserve your edits')
            os.replace(temp, self.path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)

    @contextmanager
    def batch(self):
        before = self.path.stat().st_mtime_ns if self.path.exists() else None
        workbook = load_workbook(self.path) if before is not None else Workbook()
        if before is None:
            workbook.active.title = 'Videos'
        self._batch_workbook = workbook
        self._batch_dirty = False
        try:
            yield self
            if self._batch_dirty:
                self._save(workbook, before)
        finally:
            self._batch_workbook = None
            self._batch_dirty = False
            workbook.close()

    def worksheet_titles(self):
        return self.operation(lambda wb:list(wb.sheetnames))

    def worksheet(self,title):
        if not self.operation(lambda wb:title in wb.sheetnames):raise WorksheetNotFound(title)
        return LocalWorksheet(self,title)

    def add_worksheet(self,title,**kwargs):
        def add(wb):
            if title not in wb.sheetnames:wb.create_sheet(title)
        self.operation(add,write=True)
        return LocalWorksheet(self,title)

class LocalWorksheet:
    def __init__(self,book,title):self.book,self.title=book,title

    def get_all_values(self):
        def read(wb):
            rows=[[str(v) if v is not None else '' for v in row] for row in wb[self.title].iter_rows(values_only=True)]
            while rows and not any(rows[-1]):rows.pop()
            for row in rows:
                while row and row[-1]=='':row.pop()
            return rows
        return self.book.operation(read)

    @staticmethod
    def put(ws,row,col,value):
        cell=ws.cell(row,col)
        cell.value=str(value) if value is not None else ''
        cell.data_type='s'
        cell.alignment=Alignment(vertical='top',wrap_text=True)
        if row==1:
            cell.font=Font(bold=True,color='FFFFFF')
            cell.fill=PatternFill('solid',fgColor='16324F')
            ws.freeze_panes='A2'
            ws.column_dimensions[cell.column_letter].width=28

    def append_row(self,values,**kwargs):
        def write(wb):
            ws=wb[self.title]
            # Excel counts formatted empty cells in max_row.
            last_data_row = next(
                (index for index, cells in enumerate(reversed(tuple(ws.values)))
                 if any(value not in (None, "") for value in cells)),
                ws.max_row,
            )
            row = ws.max_row - last_data_row + 1
            for col,value in enumerate(values,1):self.put(ws,row,col,value)
        self.book.operation(write,write=True)

    def batch_update(self,updates,**kwargs):
        def write(wb):
            ws=wb[self.title]
            for update in updates:
                col,row,_,_=range_boundaries(update['range'])
                for offset,values in enumerate(update['values']):
                    for i,value in enumerate(values):self.put(ws,row+offset,col+i,value)
        self.book.operation(write,write=True)
