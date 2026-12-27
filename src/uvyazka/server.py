"""Local MCP interface. The host supplies the model; this server has no model client."""
from __future__ import annotations

import asyncio
from functools import wraps
import inspect

from .core import Workspace


def build_server(workspace: Workspace | None = None):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError("Install the MCP extra: pip install 'uvyazka[mcp]'") from exc
    class ResponsiveFastMCP(FastMCP):
        def add_tool(self, fn, *args, **kwargs):
            # FastMCP 1.x executes synchronous functions on its event loop.
            # Native reads/IFC validation must not block status or cancellation.
            if not inspect.iscoroutinefunction(fn):
                original = fn

                @wraps(original)
                async def worker(*arguments, **keywords):
                    return await asyncio.to_thread(original, *arguments, **keywords)

                fn = worker
            return super().add_tool(fn, *args, **kwargs)

    memory = workspace or Workspace()
    mcp = ResponsiveFastMCP("uvyazka")
    read = {"readOnlyHint": True, "idempotentHint": True}

    from .intake import ProjectIntake
    intake = ProjectIntake(memory)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False})
    def import_project_folder(source_root: str, name: str = "", project_id: str | None = None) -> dict:
        """Register an explicitly supplied local folder and start incremental literal extraction in background.
        Same source root reuses its project and database, including UI-created projects. Originals remain read-only.
        Keep intake_id and project_id; poll get_project_intake before semantic review. Requires user's folder scope.
        """
        return intake.import_folder(source_root, name, project_id)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    def link_project_source_folder(project_id: str, alias: str, source_root: str) -> dict:
        """Attach an explicitly authorized local folder to an existing project without copying originals.
        Documents get stable paths under the alias. Use scan_project_sources to index selected files.
        """
        return memory.link_source_folder(project_id, alias, source_root)

    @mcp.tool(annotations=read)
    def list_project_source_folders(project_id: str) -> dict:
        """List the primary folder (empty alias) and any linked source folders in this project."""
        return {"sources": [{"alias": alias, "source_root": str(path)}
                            for alias, path in memory.source_roots(project_id).items()]}

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    def scan_project_sources(project_id: str, source_alias: str, relative_prefix: str | None = None,
                             limit: int = 20, retry_failed: bool = False) -> dict:
        """Index one source folder or an explicit file/subfolder within it. Empty alias selects the primary folder.
        Run more batches while remaining_in_batch is positive. Other source scopes are preserved.
        """
        from .ingest import scan
        if not 1 <= limit <= 100:
            raise ValueError("Choose 1–100 files per call")
        return scan(memory, project_id, limit, source_alias=source_alias, relative_prefix=relative_prefix,
                    retry_failed=retry_failed)

    @mcp.tool(annotations=read)
    def get_project_intake(intake_id: str | None = None, project_id: str | None = None, limit: int = 10) -> dict:
        """Read shared UI/MCP intake progress, journal, literal coverage and resumability; no model inference.
        Without IDs list recent intakes, including incomplete UI uploads. A ready index is not an engineering audit.
        """
        return intake.get(intake_id, project_id, limit)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False})
    def resume_project_intake(intake_id: str, retry_failed: bool = False) -> dict:
        """Continue/re-scan a saved intake after interruption. Optional explicit retry of failed literal readers.
        Partial file transfer must finish in the UI first. An active worker is not duplicated across clients.
        """
        intake.start(intake_id, retry_failed)
        return intake.get(intake_id)

    @mcp.tool(annotations=read)
    def list_technology_sources(query: str = "") -> dict:
        """Find metadata of manually inspected TTK reference cards. These are candidates, not accepted current project requirements."""
        from .library import list_technology_sources as list_sources
        return list_sources(query)

    @mcp.tool(annotations=read)
    def list_projects() -> dict:
        """List explicitly registered projects. Choose project_id for every subsequent call."""
        return memory.list_projects()

    @mcp.tool(annotations=read)
    def list_project_registers(project_id: str) -> dict:
        """List shared editable register schemas and revisions for a project."""
        from .project_registers import ProjectRegisters
        return ProjectRegisters(memory, project_id).list()

    @mcp.tool(annotations=read)
    def read_project_register(project_id: str, register_id: str, group_by: list[str] | None = None,
                              query: str = "", filters: dict[str, str] | None = None, offset: int = 0, limit: int = 40) -> dict:
        """Read a page of register rows, grouped by any ordered list of field IDs.
        Filter values are case-insensitive substrings. An empty grouping list shows flat rows.
        """
        from .project_registers import ProjectRegisters
        return ProjectRegisters(memory, project_id).view(register_id, group_by, query, filters, offset, limit)

    @mcp.tool(annotations=read)
    def read_project_register_record(project_id: str, register_id: str, row_id: str) -> dict:
        """Read one stable register record with source metadata and linked project records."""
        from .project_registers import ProjectRegisters
        return ProjectRegisters(memory, project_id).record(register_id, row_id)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    def link_project_register_records(project_id: str, left: str, right: str, links: list[dict]) -> dict:
        """Replace the links between two specified registers with validated row IDs and explicit basis.
        Each link has left_row, right_row and basis. Clicking either record resolves both directions.
        """
        from .project_registers import ProjectRegisters
        return ProjectRegisters(memory, project_id).replace_links(left, right, links)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False})
    def save_project_register(project_id: str, register_id: str, title: str, fields: list[dict], rows: list[dict],
                              group_by: list[str] | None = None, expected_revision: int = 0,
                              reason: str | None = None) -> dict:
        """Save a complete register with optimistic revision. Fields have id and label; each row has
        id, ordered cells and optionally a relative source_path from this project. A save replaces
        the register's rows atomically. Use revision 0 for a new register. Source files are read-only.
        """
        from .project_registers import ProjectRegisters
        from .meeting_work import TASKS
        if register_id == TASKS:
            raise ValueError("Для изменения поручений используйте propose_meeting_action и подтверждение в панели.")
        return ProjectRegisters(memory, project_id).save(register_id, title, fields, rows, group_by or [],
                                                        expected_revision, reason=reason)

    @mcp.tool(annotations=read)
    def preview_project_batch(project_id: str, changes: dict) -> dict:
        """Preview a batch of additions and partial updates without writing any records.

        Provide reason and up to 200 operations across rows, tasks and links.
        A row has register_id, row_id, values keyed by field ID, and optional source_path and sources.
        A task has task_id and values using the fields of propose_meeting_action.
        A link has left_register, left_row, right_register, right_row and basis. It can refer to
        a row or task in the same batch. Reuse stable IDs and omit fields that should stay unchanged.
        Show the returned before/after differences before calling apply_project_batch.
        """
        from .project_batch import ProjectBatch
        return ProjectBatch(memory, project_id).preview(changes)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    def apply_project_batch(project_id: str, changes: dict, preview_token: str, request_id: str) -> dict:
        """Apply the reviewed batch of rows, tasks and links in one transaction.

        Pass the same changes and token from preview_project_batch. A stale token saves nothing.
        This writes directly to the shared project registers. It does not confirm existing meeting proposals.
        Reuse request_id only when retrying the identical apply call. No originals are modified.
        """
        from .project_batch import ProjectBatch
        return ProjectBatch(memory, project_id).apply(changes, preview_token, request_id)

    @mcp.tool(annotations=read)
    def list_meeting_work(project_id: str) -> dict:
        """List confirmed meeting actions and pending proposals. Proposals require confirmation in the dashboard."""
        from .meeting_work import MeetingWork
        return MeetingWork(memory, project_id).view()

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    def register_meeting_source(project_id: str, doc_id: str, sha256: str, topic: str = "", meeting_date: str = "",
                                kind: str = "Протокол") -> dict:
        """Add a registered document to Protocols. Reuse an identical source. Literal spreadsheet rows may create drafts."""
        from .meeting_materials import MeetingMaterials
        return MeetingMaterials(memory).register(project_id, doc_id, sha256, topic, meeting_date, kind)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    def propose_meeting_action(project_id: str, task: dict, source: dict, reason: str, request_id: str,
                               task_id: str | None = None, task_version: str | None = None) -> dict:
        """Queue one proposed action or update. Source needs doc_id, sha256, block (indexed page_number) and protocol_id.
        Task needs name and may specify topic, owner, due (ISO date), status (open/waiting/review/paused/agreed/done),
        next_action and agenda (boolean). To update a task, pass its id and version from list_meeting_work.
        Keep uncertain owners/dates empty. Use read_evidence first. Only the dashboard can confirm or dismiss a proposal.
        """
        if task_id and not task_version:
            raise ValueError("Укажите версию поручения из list_meeting_work.")
        from .meeting_work import MeetingWork
        return MeetingWork(memory, project_id).propose(
            task, task_id, source, reason, request_id=request_id, task_version=task_version)

    @mcp.tool(annotations=read)
    def project_status(project_id: str) -> dict:
        """Read inventory/extraction coverage before using project facts. Indexing is not engineering acceptance."""
        return memory.project_status(project_id)

    @mcp.tool(annotations=read)
    def get_project_summary(project_id: str, query: str = "", group: str | None = None, offset: int = 0, limit: int = 30) -> dict:
        """Read automatic numerical candidates, source row/page locators, project inventory and extraction coverage.
        These are literal unreviewed candidates, not accepted facts. Open source context before record_observations.
        Filter groups tep/capacity/finance/quantities/other; query searches labels and excerpts. Continue via next_offset.
        """
        from .project_summary import ProjectSummary
        return ProjectSummary(memory,project_id).read(query,group,offset,limit)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    def build_project_summary(project_id: str, page_limit: int = 500, doc_ids: list[str] | None = None) -> dict:
        """Incrementally prepare numerical candidates from cached source blocks, without rereading originals or an LLM.
        Intake runs this automatically. Optional doc_ids selects registered sources. Repeat while
        scope_remaining_blocks > 0; remaining_blocks is project-wide. page_limit 1–2000.
        Source versions and raw values are retained; candidate matches do not accept meaning or engineering quantities.
        """
        from .project_summary import ProjectSummary
        return ProjectSummary(memory,project_id).index(page_limit,doc_ids)

    @mcp.tool(annotations=read)
    def find_documents(project_id: str, query: str = "", limit: int = 20, offset: int = 0) -> dict:
        """Find source IDs, hashes and format statuses by filename, with a continuation cursor.
        Navigation hints from path components are candidates, independent of title block fields."""
        return memory.find_documents(project_id, query, limit, offset)

    @mcp.tool(annotations=read)
    def search_project(project_id: str, query: str, limit: int = 6, doc_id: str | None = None) -> dict:
        """Search cached text with literal keyword prefixes. Returns bounded snippets; open the source before accepting numbers."""
        return memory.search_project(project_id, query, limit, doc_id)

    @mcp.tool(annotations=read)
    def read_evidence(project_id: str, doc_id: str, page_number: int = 1, offset: int = 0, max_chars: int = 5000, sha256: str | None = None, parser_revision: str | None = None) -> dict:
        """Read one bounded page/block and its literal locator; continue via next_offset. PDF page differs from drawing sheet."""
        return memory.read_evidence(project_id, doc_id, page_number, offset, max_chars, sha256, parser_revision)

    @mcp.tool(annotations=read)
    def get_project_facts(project_id: str, group: str | None = None) -> dict:
        """Read current recorded observations and source freshness. They are not automatically accepted engineering values."""
        return memory.get_project_facts(project_id, group)

    @mcp.tool(annotations=read)
    def get_reconciliation(project_id: str, status: str | None = None) -> dict:
        """Read comparable-quantity checks and unresolved/stale inputs. A complete audit requires explicit source coverage."""
        return memory.get_reconciliation(project_id, status)

    @mcp.tool(annotations=read)
    def get_evidence_chain(project_id: str, fact_id: str) -> dict:
        """Trace a recorded observation, its revision history, exact sources and dependent checks."""
        return memory.get_evidence_chain(project_id, fact_id)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    def record_observations(project_id: str, observations: list[dict], request_id: str) -> dict:
        """Append 1–40 unapproved source observations. Each needs name, group, value, raw_value, unit, basis, sources.
        Each source needs doc_id, sha256, page_number (from read_evidence); raw_value must occur in every cited block.
        For comparison include entity, property, specification and revision_set. A correction reuses id, adds
        expected_revision and correction_reason, retains history and invalidates dependent checks.
        Reuse request_id only for an identical retry. This tool never approves a technical decision or edits originals.
        """
        return memory.record_observations(project_id, observations, request_id)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    def start_project_parse(project_id: str, job_id: str, doc_ids: list[str], purpose: str) -> dict:
        """Freeze all current literal blocks for 1–20 selected documents as a model parsing job.
        Run intake or scan first. Documents with no literal blocks remain visible as blocked.
        Use purpose to specify the values and scope to extract. Same job_id and scope resume this snapshot.
        The host model does the reading; the server runs no model and starts no background parsing."""
        from .parse_work import ParseWork
        return ParseWork(memory, project_id).start(job_id, doc_ids, purpose)

    @mcp.tool(annotations=read)
    def get_project_parse(project_id: str, job_id: str | None = None, state: str = "pending",
                          offset: int = 0, limit: int = 20, verify_sources: bool = False) -> dict:
        """List saved jobs or read exact evidence locators, progress and remaining units for one job.
        Use read_evidence with each unit's source. States: pending, observed, no_data, blocked, stale, all.
        After submissions reload pending at offset=0. Use verify_sources=true for a final actual byte check.
        Counts cover selected extracted blocks, including separate entries for unreadable documents."""
        from .parse_work import ParseWork
        return ParseWork(memory, project_id).get(job_id, state, offset, limit, verify_sources)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    def submit_project_parse(project_id: str, job_id: str, request_id: str, results: list[dict]) -> dict:
        """Save 1–20 model outcomes atomically with up to 40 literal source observations.
        Each result has unit_number and state=observed|no_data|blocked. no_data/blocked require a note.
        observed needs observations with name, group, value, raw_value, unit, basis and optional
        entity/property/revision_set/specification. The exact source is taken from the job, not the model.
        For no_data on sparse PDFs provide method=visual_original and a note after visual inspection.
        Inspect corrupt pages before marking no_data. After OCR or source changes start a new
        job for the changed snapshot. Retry only identical request_id and payload. No engineering approval."""
        from .parse_work import ParseWork
        return ParseWork(memory, project_id).submit(job_id, request_id, results)

    @mcp.tool(annotations=read)
    def get_unit_catalog(dimension: str | None = None) -> dict:
        """Discover supported AEC unit kinds; pass dimension to read its symbols, aliases and exact conversions.
        Without dimension returns a compact index, not the entire dictionary. No file or project changes.
        """
        from .units import unit_catalog
        return unit_catalog(dimension)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False})
    def compare_facts(project_id: str, first_id: str, second_id: str, tolerance: str = "0") -> dict:
        """Store an exact comparison with explicit units, matching entity/property/basis/revision/specification.
        Use get_unit_catalog for symbols and base tolerance units. Supports rational scales and Celsius offsets.
        This compares recorded quantities, not an entire project.
        """
        return memory.compare_facts(project_id, first_id, second_id, tolerance)

    from .construction.tools import register_tools
    register_tools(mcp, memory)
    from .coordination import register_tools as register_coordination
    register_coordination(mcp, memory)
    from .construction.authoring_tools import register_tools as register_authoring
    register_authoring(mcp,memory)
    from .construction.rvt_data_tools import register_tools as register_rvt_data
    register_rvt_data(mcp,memory)
    from .construction.model_tables import register_tools as register_model_tables
    register_model_tables(mcp,memory)
    from .measurement_tools import register_tools as register_measurements
    register_measurements(mcp, memory)
    from .document_table_tools import register_tools as register_document_tables
    register_document_tables(mcp, memory)
    from .pdf_ocr import register_tools as register_pdf_ocr
    register_pdf_ocr(mcp, memory)
    from .structure_tools import register_tools as register_structure
    register_structure(mcp, memory)
    from .file_register_tools import register_tools as register_file_register
    register_file_register(mcp, memory)
    from .semantic_tools import register_tools as register_semantic
    register_semantic(mcp,memory)
    from .model_data_tools import register_tools as register_model_data
    register_model_data(mcp,memory)
    from .cad_conversion_tools import register_tools as register_cad_conversion
    register_cad_conversion(mcp,memory)
    from .engineering_tools import register_tools as register_engineering
    register_engineering(mcp,memory)
    from .yandex_disk import register_tools as register_yandex_disk
    register_yandex_disk(mcp)
    from .outlook_tools import register_tools as register_outlook
    register_outlook(mcp, memory)
    from .power_platform import register_tools as register_power_platform
    register_power_platform(mcp)
    return mcp


def main():
    # Load optional native libraries before the stdio event loop on Windows.
    import importlib.util
    if importlib.util.find_spec("ifcopenshell"):
        import numpy
        import ifcopenshell
    if importlib.util.find_spec("pandapipes"):
        try:
            import pandapipes
        except ImportError:
            # The calculation reports an unavailable solver without disabling other tools.
            pass
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
