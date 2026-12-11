from datetime import date

from pydantic import BaseModel, Field, field_validator, model_validator

SOURCE_KINDS = ("commit", "pr", "issue", "code", "doc", "overview")


class SearchFilters(BaseModel):
    author: str | None = Field(default=None, max_length=120)
    path: str | None = Field(default=None, max_length=400)
    since: date | None = None
    until: date | None = None

    @field_validator("author", "path")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value and "\0" in value:
            raise ValueError("Filters cannot contain null characters")
        return value.strip() or None if value else None

    @field_validator("path")
    @classmethod
    def normalize_path(cls, value: str | None) -> str | None:
        return value.strip("/") or None if value else None

    @model_validator(mode="after")
    def check_dates(self):
        if self.since and self.until and self.since > self.until:
            raise ValueError("The start date must be on or before the end date")
        return self

    def values(self) -> dict:
        return self.model_dump(mode="json", exclude_none=True)


def path_pattern(path: str) -> str:
    return path.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"
