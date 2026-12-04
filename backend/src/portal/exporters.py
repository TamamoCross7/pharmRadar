import csv
import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from src.drugs.schemas import DrugDetail


def build_csv_bytes(headers: list[str], rows: list[list[Any]]) -> bytes:
    """Serialize tabular data as UTF-8 BOM CSV for Excel compatibility."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(["" if val is None else str(val) for val in row])
    return buffer.getvalue().encode("utf-8-sig")


def build_xlsx_bytes(sheet_title: str, headers: list[str], rows: list[list[Any]]) -> bytes:
    """Serialize tabular data as a styled .xlsx workbook (sync; call via run_in_threadpool)."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    ws.append(headers)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font

    for row in rows:
        ws.append(["" if val is None else val for val in row])

    for idx, col in enumerate(ws.columns, start=1):
        max_len = max((len(str(cell.value or "")) for cell in col[:100]), default=10)
        col_letter = ws.cell(row=1, column=idx).column_letter
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 48)

    output = io.BytesIO()
    wb.save(output)
    wb.close()
    return output.getvalue()


def render_drug_markdown(detail: DrugDetail) -> str:
    """Render a structured Chinese single-drug research dossier in Markdown."""
    lines = [
        f"# 单药研发档案：{detail.canonical_name}",
        "",
        "## 1. 基础信息",
        f"- **标准名称**：{detail.canonical_name}",
        f"- **通用名 (INN)**：{detail.inn_name or '-'}",
        f"- **药物模态**：{detail.modality}",
        f"- **最高研发阶段**：{detail.highest_phase or '-'}",
        f"- **ChEMBL ID**：{detail.chembl_id or '-'}",
        f"- **FDA UNII**：{detail.fda_unii or '-'}",
        "",
        "## 2. 作用靶点与机制 (MoA)",
    ]
    if detail.targets:
        for tgt in detail.targets:
            acc = tgt.uniprot_accession or "-"
            lines.append(
                f"- **{tgt.hgnc_symbol}** ({tgt.name or '-'} / UniProt: `{acc}`) "
                f"— `{tgt.action_type or '-'}`：{tgt.mechanism_of_action or '-'}"
            )
    else:
        lines.append("- 暂无已关联靶点记录")

    lines.extend(["", "## 3. 别名与研发代号"])
    if detail.aliases:
        lines.append(", ".join(f"`{a.alias}`" for a in detail.aliases))
    else:
        lines.append("- 暂无别名记录")

    lines.extend(["", "## 4. FDA 监管批准记录"])
    if detail.approvals:
        lines.append("| 机构 | 申请号 | 批准日期 | 商品名 | 审批类型 | 出处 |")
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- |")
        for app in detail.approvals:
            lines.append(
                f"| {app.agency} | {app.application_number} | {app.approval_date or '-'} | "
                f"{app.brand_name or '-'} | {app.approval_type or '-'} | {app.source_url or '-'} |"
            )
    else:
        lines.append("- 暂无监管批准记录")

    lines.extend(["", f"## 5. 近期关联临床试验（展示 {len(detail.trials)} 条）"])
    if detail.trials:
        lines.append("| NCT 编号 | 阶段 | 招募状态 | 公布结果 | 最近更新 | 试验标题 |")
        lines.append("| :--- | :--- | :--- | :--- | :--- | :--- |")
        for tr in detail.trials:
            lines.append(
                f"| {tr.nct_id} | {tr.phase or '-'} | {tr.overall_status or '-'} | "
                f"{'是' if tr.has_results else '否'} | {tr.last_update_posted_date or '-'} | "
                f"{tr.brief_title} |"
            )
    else:
        lines.append("- 暂无关联临床试验")

    lines.extend(["", "## 6. 关联医学文献"])
    if detail.evidence_docs:
        for doc in detail.evidence_docs:
            tag = "[预印本] " if doc.is_preprint else ""
            lines.append(
                f"- {tag}**{doc.title}** ({doc.source_name}, {doc.external_id}) — {doc.url or '-'}"
            )
    else:
        lines.append("- 暂无关联文献")

    lines.append("")
    return "\n".join(lines)
