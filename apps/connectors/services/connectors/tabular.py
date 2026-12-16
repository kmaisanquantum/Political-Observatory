"""CSV and Excel dataset connectors."""
import csv
import io

from ..base import BaseConnector, ConnectorItem, FetchResult, parse_date, register
from ...models import ConnectorType


@register
class CsvConnector(BaseConnector):
    connector_type = ConnectorType.CSV
    label = "CSV dataset"

    def fetch(self, cursor):
        response = self.client.fetch(self.url, params=self.params)
        text = response.text
        delimiter = self.config.get("delimiter", ",")
        reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
        id_field = self.config.get("id_field", "")
        items = []
        for index, row in enumerate(reader):
            clean = {k: (v if v is not None else "") for k, v in row.items() if k}
            external_id = str(clean.get(id_field)) if id_field and clean.get(id_field) else f"row-{index}"
            items.append(self._item(external_id, clean))
            if len(items) >= self.max_records:
                break
        return FetchResult(items=items, cursor={"rows": len(items)}, bytes_fetched=len(response.content))

    def _item(self, external_id, row):
        title = row.get(self.config.get("title_field", ""), "") or external_id
        date = parse_date(row.get(self.config.get("date_field", "")))
        return ConnectorItem(external_id=external_id, title=str(title)[:400], published_date=date,
                             payload={"kind": "tabular", "row": row}, raw=row)


@register
class ExcelConnector(BaseConnector):
    connector_type = ConnectorType.EXCEL
    label = "Excel dataset"

    def fetch(self, cursor):
        from openpyxl import load_workbook

        response = self.client.fetch(self.url, params=self.params)
        workbook = load_workbook(io.BytesIO(response.content), read_only=True, data_only=True)
        sheet = workbook[self.config["sheet"]] if self.config.get("sheet") else workbook.worksheets[0]
        rows = sheet.iter_rows(values_only=True)
        header = None
        items = []
        id_field = self.config.get("id_field", "")
        for index, raw_row in enumerate(rows):
            if index == 0 and self.config.get("has_header", True):
                header = [str(c) if c is not None else f"col{i}" for i, c in enumerate(raw_row)]
                continue
            values = ["" if cell is None else cell for cell in raw_row]
            row = dict(zip(header or [f"col{i}" for i in range(len(values))], values))
            external_id = str(row.get(id_field)) if id_field and row.get(id_field) else f"row-{index}"
            title = row.get(self.config.get("title_field", ""), "") or external_id
            items.append(ConnectorItem(external_id=external_id, title=str(title)[:400],
                                       published_date=parse_date(row.get(self.config.get("date_field", ""))),
                                       payload={"kind": "tabular", "row": row}, raw=row))
            if len(items) >= self.max_records:
                break
        return FetchResult(items=items, cursor={"rows": len(items)}, bytes_fetched=len(response.content))
