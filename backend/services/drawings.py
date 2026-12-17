from errors import ProjectNotFound
from typing import cast


from models.schemas import DrawingSummary
from services.drawing_store import search_drawings
from services.drawing_workspace import drawing_file_api_path
from services.storage import StorageService


class DrawingService:
    def __init__(self, db):
        self.db = db
        self.storage = StorageService(db)

    def _serialize_drawing(self, drawing, project_id: int):
        file_url = drawing_file_api_path(project_id, cast(int, drawing.id))
        return DrawingSummary(
            id=drawing.id,
            project_id=drawing.project_id,
            name=drawing.name,
            source=getattr(drawing, "source", None),
            file_url=file_url,
            content_type=getattr(drawing, "content_type", None),
            page_count=getattr(drawing, "page_count", None),
        )

    def list_project_drawings(self, project_id: int):
        project = self.storage.get_project(project_id)
        if not project:
            raise ProjectNotFound(
                f"Project {project_id} not found",
                details={"project_id": project_id},
            )

        drawings = self.storage.list_drawings_by_project(project_id)

        return {
            "drawings": [
                self._serialize_drawing(drawing, project_id)
                for drawing in drawings
            ]
        }

    def catalog_project_drawings(
        self,
        project_id: int,
        *,
        query: str | None,
        limit: int,
        offset: int,
        order: str = "uploaded_desc",
    ) -> dict:
        """One page of drawings for a picker. Does not load the whole project."""
        project = self.storage.get_project(project_id)
        if not project:
            raise ProjectNotFound(
                f"Project {project_id} not found",
                details={"project_id": project_id},
            )
        drawings, total, recent_count = search_drawings(
            self.db,
            project_id,
            query=query,
            limit=limit,
            offset=offset,
            order=order,
        )
        return {
            "drawings": [self._serialize_drawing(drawing, project_id) for drawing in drawings],
            "total": total,
            "limit": limit,
            "offset": offset,
            "recent_count": recent_count,
        }
