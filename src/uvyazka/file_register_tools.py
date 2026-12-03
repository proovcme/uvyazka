"""MCP access to the register in the same project database as the dashboard."""

from .file_register import FileRegister
from .project_participants import ProjectParticipants


def register_tools(mcp, workspace):
    @mcp.tool(annotations={'readOnlyHint': True})
    def get_file_register(project_id: str, section: str = '', kind: str = 'overview', query: str = '',
                          file_type: str = '', offset: int = 0, limit: int = 40, building: str = '', stage: str = '') -> dict:
        """View project file statistics, files, sheet checks or source-backed relations.

        Use kind=overview to get exact section names and coverage. kind=files, checks and links
        are paginated. PDF stamps provide literal sheet matches. DWG names propose candidates.
        No match describes the indexed sources and does not prove a missing issued drawing.
        """
        return FileRegister(workspace, project_id).rows(section, kind, query, file_type, offset, limit, building, stage)

    @mcp.tool(annotations={'readOnlyHint': False, 'destructiveHint': False})
    def scan_file_register(project_id: str, section: str = '', limit: int = 8, retry_failed: bool = False,
                           building: str = '', stage: str = '') -> dict:
        """Read up to eight registered PDF originals by path and save small stamp/register facts.

        Repeat after the current call when remaining > 0. No original files are copied or edited.
        """
        return FileRegister(workspace, project_id).scan(section, limit, retry_failed, building, stage)

    @mcp.tool(annotations={'readOnlyHint': False, 'destructiveHint': False})
    def set_file_register_building_folder(project_id: str, folder: str, building: str = '', section: str = '', stage: str = '') -> dict:
        """Assign an existing project-relative folder to a stage or building on the file map.

        An optional section overrides the first subfolder under folder. Leave both stage and
        building empty to remove the assignment. Original files and folders are unchanged.
        """
        return FileRegister(workspace, project_id).set_building_folder(folder, building, section, stage)

    @mcp.tool(annotations={'readOnlyHint': True})
    def get_project_participants(project_id: str, stage: str = '', building: str = '', section: str = '', process: str = '') -> dict:
        """List people, organizations and their roles in project processes, including project-wide assignments."""
        return ProjectParticipants(workspace, project_id).rows(stage, building, section, process)

    @mcp.tool(annotations={'readOnlyHint': False, 'destructiveHint': False})
    def save_project_participant(project_id: str, process: str, kind: str, name: str, role: str, organization: str = '',
                                 stage: str = '', building: str = '', section: str = '', id: str = '', revision: int = 0) -> dict:
        """Add or edit a process assignment. kind is person or organization. Use id and revision to edit."""
        return ProjectParticipants(workspace, project_id).save(
            process, kind, name, role, organization, stage, building, section, id, revision)
