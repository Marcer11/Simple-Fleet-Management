"""Bodové konto řidiče - každý uživatel eviduje jen svoje body (zápisy z registru řidičů)."""
from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import relationship

from .base import Base

# Výchozí pravidla podle zákona o silničním provozu (u uživatele lze změnit - zákon se může změnit)
DEFAULT_POINTS_MAX = 12            # dosažením se pozbývá řidičské oprávnění
DEFAULT_DEDUCT_MONTHS = 12         # po tolika měsících od posledního zápisu bodů ...
DEFAULT_DEDUCT_POINTS = 4          # ... se odečte tolik bodů (a dál vždy po stejné době)
DEFAULT_TRAINING_POINTS = 4        # odečet za školení bezpečné jízdy (jednou za kalendářní rok, na žádost)


class PointEntry(Base):
    """Zápis bodů (kladné číslo) nebo ruční odečet (záporné číslo, např. školení bezpečné jízdy)."""
    __tablename__ = "point_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    record_date = Column(Date, nullable=False)        # den zápisu (právní moci) - od něj běží lhůta odečtu
    offense_date = Column(Date, nullable=True)        # kdy se přestupek stal
    points = Column(Integer, nullable=False)
    description = Column(String(200), nullable=True)
    note = Column(Text, nullable=True)
    # Pokuta zapsaná jako výdaj (kategorie „Pokuta“); smazáním výdaje body nezmizí
    expense_id = Column(Integer, ForeignKey("expenses.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime, nullable=False, server_default=func.now())

    user = relationship("User")
    expense = relationship("Expense")

    @property
    def is_deduction(self):
        return self.points < 0
