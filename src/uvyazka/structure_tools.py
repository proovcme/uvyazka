"""The same source catalog used by the local dashboard."""
from .project_structure import ProjectStructure


def register_tools(mcp,workspace):
    from .lifecycle_tools import register_tools as register_lifecycle
    register_lifecycle(mcp, workspace)
    read={'readOnlyHint':True,'idempotentHint':True}
    write={'readOnlyHint':False,'destructiveHint':False,'idempotentHint':False}
    from .review_work import ReviewWork

    @mcp.tool(annotations=read)
    def get_equipment_kit(project_id: str, object_id: str, run_id: str | None = None) -> dict:
        """List the object's registered PDF sources and equipment groups, and read its latest or exact kit run.
        Reports contain pairwise findings with source pages, ambiguous matches and missing evidence.
        A changed original or extraction marks that source stale. This is a selected-scope, unapproved review."""
        from .equipment_kit import EquipmentKit
        return EquipmentKit(workspace,project_id).get(object_id,run_id)

    @mcp.tool(annotations={**write,'idempotentHint':True})
    def run_equipment_kit(project_id: str, object_id: str, profile: str,
                          sources: dict[str, dict]) -> dict:
        """Find equipment differences in three explicitly selected PDF snapshots: pd, rd, and approved tz.
        Use get_equipment_kit for profile IDs, object documents and hashes. Each role requires
        {doc_id, sha256, pages}; pages are 1–12 physical PDF page numbers. The selected TZ is supplied
        by the caller. Compares extracted type, model, count, unit power and operating/reserve units.
        OCR, unknown rating conditions and missing values stay visible. Identical runs reuse their record.
        Saves the report in the object card. No source document is changed or approved."""
        from .equipment_kit import EquipmentKit
        return EquipmentKit(workspace,project_id).run(object_id,profile,sources)

    @mcp.tool(annotations=read)
    def export_review_report(project_id: str,task_id: str,format: str='json',revision: int | None=None,panel_url: str='') -> dict:
        """Export every unit of one selected review task as JSON, CSV, Markdown or printable HTML, without approving it.
        Use format='html' for a paired source statement with a finding and next action per point.
        Returns filename, content_type and content for the caller to save. Includes fixed scope, counts,
        source paths/hashes/locators, pinned check details, questions, blocked work and stale results.
        Uses actual hashes and a consistent task/analysis DB snapshot; no UI pagination truncation.
        revision optionally exports task history, evaluated against current source/analysis freshness.
        Optional panel_url is an HTTP loopback origin for clickable source links; it is never fetched.
        Stale conclusions are preserved but not counted as reviewed. Does not prove a complete project,
        current approved issue, engineering correctness or resolution of findings. No original is modified."""
        from .review_report import ReviewReport
        return ReviewReport(workspace,project_id).export(task_id,format,revision,panel_url)

    @mcp.tool(annotations=read)
    def read_specification_rows(project_id: str, table_id: str, offset: int = 0, limit: int = 30,
                                header_table_id: str | None = None, verify_source: bool = True) -> dict:
        """Read equipment, products and materials specification candidates from the shared source grid.
        Get table_id from get_project_structure(kind='tables'). Every source row stays in pagination.
        PDF includes physical page, cell coordinates and page stamp candidates when available.
        Office includes source cell IDs, raw quantity/unit, separate formula cache and issue sheet candidates.
        For a headerless continuation explicitly provide a compatible header_table_id from the same snapshot.
        Rows, section scope, reserves, revisions and ambiguous layouts require source review.
        Uses stored literal cells without summing, substituting merged values or approving a quantity."""
        from .specification_source import read_specification
        return read_specification(ProjectStructure(workspace, project_id), table_id, offset, limit,
                                  header_table_id, verify_source)

    @mcp.tool(annotations=read)
    def calculate_structure_expression(project_id: str,table_id: str,expression: str) -> dict:
        """Recalculate chosen XLSX/XLSM scalar arithmetic from stored literal cells, with exact fractions and source trace.
        Supports same-worksheet A1/$A$1 references, numbers, + - * / and parentheses, including referenced
        formula chains. Example: K61+K62+K63. Does not trust cached formula values: reports matches/differs/missing.
        Blank, absent, text, boolean, merged continuation and cycles are explicit errors, never zero.
        No Excel execution, functions/ranges, external/sheet links or XLS formula recovery. Bound: 128 cells,
        2048 characters per expression, depth 32. Caller determines units, meaning and comparable scope.
        Verify actual source hashes; save the returned expression/trace in an analysis for project memory."""
        from .structure_calculation import StructureCalculation
        return StructureCalculation(workspace,project_id).calculate(table_id,expression)

    @mcp.tool(annotations={'readOnlyHint':False,'destructiveHint':False,'idempotentHint':True})
    def create_review_task(project_id: str,task_id: str,title: str,scope: str,units: list[dict],request_id: str,actor: str='model',object_id: str | None=None) -> dict:
        """Create a bounded shared review inventory, not an autonomous model job.
        Select 1–200 units: each has id,title,sources (1–8 registered doc_id/sha256 anchors;
        optional physical PDF page_number or table_id/row_number and optional label up to 80 chars).
        Put the plan callout in the unit title. Use notes for the next action. All start pending.
        Inventory is immutable: do not omit difficult rows or claim complete-project coverage.
        Optional object_id links the task to an existing row of the objects register.
        Describe exclusions/revision uncertainties in scope. No source files are modified."""
        return ReviewWork(workspace,project_id).create(task_id,title,scope,units,request_id,actor,object_id)

    @mcp.tool(annotations={'readOnlyHint':False,'destructiveHint':False,'idempotentHint':True})
    def update_review_task(project_id: str,task_id: str,updates: list[dict],expected_revision: int,request_id: str,reason: str,actor: str='model') -> dict:
        """Checkpoint 1–200 units with optimistic revision and an audit reason; human/model share this work.
        Each patch needs unit_id and state (pending|working|blocked|reviewed), notes, sources and/or result.
        A reviewed unit requires result={analysis_id,reader,revision,check_id}: pin one named data.checks entry
        in save_structure_analysis. All unit sources must be cited there. unchecked cannot complete a unit.
        A question/discrepancy can finish the selected investigation without approving the project.
        Changed sources/results become needs_recheck; explicitly refresh anchors and result to rebase.
        Notes-only updates preserve stale evidence. An identical request_id retries its saved receipt."""
        return ReviewWork(workspace,project_id).update(task_id,updates,expected_revision,request_id,reason,actor)

    @mcp.tool(annotations=read)
    def get_decision_readiness(project_id: str, verification: list[str], validation: list[str]) -> dict:
        """Check selected review tasks before a decision. Supply two disjoint lists of task IDs
        from get_review_tasks (20 total). Use verification for schema/completeness checks and
        validation for requirements/design checks. Empty lists mean missing coverage.
        Reads latest task revisions and checks actual source hashes. Inspect issues via
        export_review_report with the returned task_id and revision. No approval or project-wide claim."""
        from .decision_readiness import decision_readiness
        return decision_readiness(workspace, project_id, verification, validation)

    @mcp.tool(annotations=read)
    def get_review_tasks(project_id: str,task_id: str | None=None,offset: int=0,limit: int=20,unit_offset: int=0,unit_limit: int=40,revision: int | None=None,verify_source: bool=True,query: str='',object_id: str | None=None) -> dict:
        """Resume persisted review work, actual source hashes, pinned results and a suggested next unit.
        Without task_id: paginated summaries; optional object_id filters to the object's tasks.
        With task_id: selected units, source/check locators and counts.
        Follow next_unit_offset to inspect all units. Counts cover the immutable selected inventory only.
        revision reads history; head_revision guards edits. next_action is a suggestion, not background work.
        Blocked units wait for missing input; no model API is invoked and no engineering approval is granted."""
        return ReviewWork(workspace,project_id).get(task_id,offset,limit,unit_offset,unit_limit,revision,verify_source,query,object_id)

    @mcp.tool(annotations=write)
    def build_project_structure(project_id: str,doc_id: str | None=None,unit_limit: int=5,document_limit: int=3,retry_failed: bool=False,start_unit: int | None=None) -> dict:
        """Resume literal PDF pages/tables, Excel worksheets/cells, Word XML parts/tables or CSV.
        Uses registered source hashes and the shared project DB. Call scan first. Bounded batches:
        repeat until scope_coverage.pending_documents=0 for the selected document scope; failed/unsupported sources are explicit, not errors
        in the engineering project. Formulas are NOT calculated, Word parts are NOT physical pages.
        Header/profile candidates do not approve facts. retry_failed=true retries a failed batch once;
        use false for subsequent progress calls. start_unit targets a 1-based PDF page, worksheet or Word part
        in one explicit doc_id; unvisited earlier units remain pending. A targeted-page task need not clear
        pending units outside that selection. No model API or external uploads."""
        return ProjectStructure(workspace,project_id).build(doc_id,unit_limit,document_limit,retry_failed,start_unit)

    @mcp.tool(annotations=read)
    def get_project_structure(project_id: str,kind: str='sheets',query: str='',doc_id: str | None=None,offset: int=0,limit: int=40,history: bool=False,analysis_id: str | None=None) -> dict:
        """Navigate current registered source versions: kind=sheets|tables|documents|analyses.
        Physical PDF pages, Excel sheets, logical Word parts remain distinct. Coverage reports unfinished,
        failed and unsupported documents separately. Analyses keeps caller interpretations, links, questions;
        history=true includes old analysis revisions. Navigation does not parse originals or verify bytes.
        With kind=analyses and exact analysis_id, return the two latest reader lanes with actual SHA checks."""
        if analysis_id is not None:
            if kind!='analyses':raise ValueError('analysis_id requires kind=analyses')
            from .structure_analysis import StructureAnalysis
            return StructureAnalysis(workspace,project_id).read(analysis_id)
        return ProjectStructure(workspace,project_id).catalog(kind,query,doc_id,offset,limit,history)

    @mcp.tool(annotations={'readOnlyHint':False,'destructiveHint':False,'idempotentHint':True})
    def save_structure_analysis(project_id: str,analysis_id: str,table_id: str | None,title: str,summary: str,data: dict,
                                reader: str,request_id: str,expected_revision: int=0,reason: str='',
                                related_tables: list[dict] | None=None,evidence_cells: list[str] | None=None,
                                related_sources: list[dict] | None=None) -> dict:
        """Persist YOUR interpretation so the person/model can resume it. No inference or model API is run.
        data is free JSON: column meanings, row sections, scope, mappings, calculations, questions, task coverage.
        reader=model|human have separate histories. related_tables needs table_id,relation,reason; all pointers
        must belong to this project and current source bytes. evidence_cells cite exact main/related cell_ids.
        related_sources cites up to 20 registered originals even without extracted tables (scans/schemes):
        doc_id, sha256, reason and optional physical PDF page_number. Changed originals stale the note.
        table_id=null is allowed for a source-only analysis; at least one table or related source is required.
        First revision=0; a correction needs previous expected_revision and reason. Same request_id only
        retries identical input. Engineering values are never approved. Read through get_project_structure
        kind=analyses (history=true for past revisions), or analyses in read_structure_table."""
        from .structure_analysis import StructureAnalysis
        return StructureAnalysis(workspace,project_id).save(analysis_id,table_id,title,summary,data,reader,request_id,
                                                            expected_revision,reason,related_tables,evidence_cells,related_sources)

    @mcp.tool(annotations=read)
    def read_structure_table(project_id: str,table_id: str,offset: int=0,limit: int=40,column_offset: int=0,column_limit: int=20,verify_source: bool=True) -> dict:
        """Read persisted literal cells, locators, merge owners, formula/cache and human/model readings.
        Offsets are zero-based row/column windows. Default verifies source SHA; no repeated parsing.
        Source freshness and current_registered_version must be checked before using a result.
        A parser match does not establish an accepted engineering value. Source units are not inferred."""
        return ProjectStructure(workspace,project_id).read(table_id,offset,limit,column_offset,column_limit,verify_source)

    @mcp.tool(annotations={'readOnlyHint':False,'destructiveHint':False,'idempotentHint':True})
    def record_structure_review(project_id: str,cell_id: str,reader: str,observed_text: str | None,state: str,
                                method: str,request_id: str,reason: str='',expected_revision: int=0) -> dict:
        """Append a human/model reading beside the immutable parser cell, never over it.
        reader=model|human; method=visual_original|native_source|cached_extraction (the last is NOT independent).
        state=value|empty|absent|formula|merged_continuation|unresolved_empty|unresolved_or_merged|unresolved_merge|question|unreadable.
        Questions/unreadable and corrections require reason. Use exact cell_id; expected_revision is 0 first,
        then the previous reading revision for that reader. Reuse request_id only for identical retries.
        Keeps history and literal/numeric match, discrepancy or stale status; never accepts facts."""
        return ProjectStructure(workspace,project_id).review(cell_id,reader,observed_text,state,method,request_id,reason,expected_revision)
