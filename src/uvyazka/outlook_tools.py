"""MCP tools for the local Outlook mailbox and project correspondence."""
from .outlook_mail import OutlookMail


def register_tools(mcp, memory):
    outlook = OutlookMail(memory)
    read = {"readOnlyHint": True, "idempotentHint": True}

    @mcp.tool(annotations=read)
    def outlook_status(backend: str = "profile") -> dict:
        """List local Outlook mailboxes without reading mail. Pass backend='cache' for OST/PST files."""
        return outlook.status(backend)

    @mcp.tool(annotations=read)
    def search_outlook_mail(project_id: str, query: str = "", sender: str = "",
                            from_date: str = "", to_date: str = "", mailbox: str = "",
                            project_terms: list[str] | None = None, folder_scope: str = "inbox_sent",
                            include_body: bool = False, limit: int = 30, offset: int = 0,
                            scan_limit: int = 5000, backend: str = "auto") -> dict:
        """Find messages in local Outlook by sender, inclusive local dates and text, with reusable references.

        Searches subject and sender/recipient fields. Set include_body to search the plain-text body too.
        Set project_terms to require project phrases. If query and sender are empty, defaults to the project name.
        Use folder_scope='all' for other folders. Backend 'auto' omits public and delegated stores unless
        a mailbox is specified, and falls back to local OST/PST if the profile could not examine messages.
        Use 'cache' or 'profile' for an explicit source, including profile archives.
        Check origin, complete and errors before asserting coverage.
        """
        return outlook.search(project_id, query=query, sender=sender, from_date=from_date, to_date=to_date,
                              mailbox=mailbox, project_terms=project_terms, folder_scope=folder_scope,
                              include_body=include_body, limit=limit, offset=offset, scan_limit=scan_limit,
                              backend=backend)

    @mcp.tool(annotations=read)
    def read_outlook_mail(reference: str, offset: int = 0, max_chars: int = 12000) -> dict:
        """Read a local Outlook message, recipients, plain-text body and attachment metadata.

        Page the text with next_offset. Use prepare_outlook_import to save the originals into a project.
        """
        return outlook.read(reference, offset, max_chars)

    @mcp.tool(annotations={"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True})
    def prepare_outlook_import(project_id: str, messages: list[dict], register_id: str = "correspondence") -> dict:
        """Archive selected Outlook sources and attachments and preview correspondence changes.

        Each selection requires reference and supports summary, number, date, sender, recipient and direction.
        Supply row_id to resolve an existing ambiguous register entry. Forwarded copies with the same official
        number share one row. The profile supplies MSG copies. The cache supplies headers, body and extracted files.
        This tool writes project source files and indexes them; it does not edit registers.
        Pass changes and preview.preview_token to apply_project_batch after review. To include tasks or
        links to project objects/stages, add them to changes and run preview_project_batch again.
        """
        return outlook.prepare(project_id, messages, register_id)
