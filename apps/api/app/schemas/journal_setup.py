from pydantic import BaseModel


class LanguageOut(BaseModel):
    tag: str
    name: str


class LicenseOut(BaseModel):
    id: str
    name: str
    url: str


class AssistantOut(BaseModel):
    id: str
    name: str


class Catalog(BaseModel):
    languages: list[LanguageOut]
    licenses: list[LicenseOut]
    assistants: list[AssistantOut]
    providers: list[str]
    required_to_open: list[str]
