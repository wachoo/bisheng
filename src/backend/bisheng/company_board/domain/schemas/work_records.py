from datetime import date

from pydantic import BaseModel, Field, model_validator


class WorkRecordQuery(BaseModel):
    start_date: date | None = Field(default=None, ge=date(1000, 1, 2))
    end_date: date | None = Field(default=None, ge=date(1000, 1, 2))
    page: int = Field(default=1, ge=1, le=2_147_483_647)
    page_size: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def validate_range(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("结束日期不能早于开始日期")
        return self
