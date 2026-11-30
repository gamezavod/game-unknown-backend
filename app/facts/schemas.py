from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FactTopic = Literal["Мир игры", "Математика", "Русский язык"]


class FactResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    topic: FactTopic
    text: str = Field(min_length=1)
