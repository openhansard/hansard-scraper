from sqlalchemy import ARRAY, BigInteger, Column, Integer
from sqlmodel import Field, SQLModel


class ReportSearchWordMask(SQLModel, table=True):
    __tablename__ = "report_search_word_mask"

    lexeme: str = Field(primary_key=True)

    report_ids: list[int] = Field(sa_column=Column(ARRAY(Integer), nullable=False))
    left_low: list[int] = Field(sa_column=Column(ARRAY(BigInteger), nullable=False))
    left_high: list[int] = Field(sa_column=Column(ARRAY(BigInteger), nullable=False))
    right_low: list[int] = Field(sa_column=Column(ARRAY(BigInteger), nullable=False))
    right_high: list[int] = Field(sa_column=Column(ARRAY(BigInteger), nullable=False))
