"""Choix d'une période : une durée jusqu'à aujourd'hui, ou deux dates."""

from datetime import datetime, time, timedelta

from PySide6.QtCore import QDate, Signal
from PySide6.QtWidgets import QComboBox, QDateEdit, QHBoxLayout, QWidget

from medphyssuivi.dessin import Periode

# Libellé, et nombre de jours jusqu'à aujourd'hui ; None pour tout, 0 pour un choix de dates.
PERIODES = (
    ("Toutes les mesures", None),
    ("12 derniers mois", 365),
    ("3 dernières années", 1096),
    ("5 dernières années", 1826),
    ("Du… au…", 0),
)


class ChoixPeriode(QWidget):
    """Une liste de durées, et deux dates quand elles sont à choisir."""

    change = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.liste = QComboBox()
        for libelle, jours in PERIODES:
            self.liste.addItem(libelle, jours)
        aujourd_hui = QDate.currentDate()
        self.debut = QDateEdit(aujourd_hui.addYears(-1))
        self.fin = QDateEdit(aujourd_hui)
        ligne = QHBoxLayout(self)
        ligne.setContentsMargins(0, 0, 0, 0)
        ligne.addWidget(self.liste)
        for champ in (self.debut, self.fin):
            champ.setCalendarPopup(True)
            champ.setDisplayFormat("dd/MM/yyyy")
            champ.hide()
            champ.dateChanged.connect(self.change)
            ligne.addWidget(champ)
        self.liste.currentIndexChanged.connect(self._sur_choix)

    def _sur_choix(self) -> None:
        dates_choisies = self.liste.currentData() == 0
        self.debut.setVisible(dates_choisies)
        self.fin.setVisible(dates_choisies)
        self.change.emit()

    def reprendre(self, autre: "ChoixPeriode") -> None:
        """Copie le choix fait ailleurs."""
        self.debut.setDate(autre.debut.date())
        self.fin.setDate(autre.fin.date())
        self.liste.setCurrentIndex(autre.liste.currentIndex())

    def periode(self) -> Periode | None:
        """La période choisie, None pour toutes les mesures."""
        jours = self.liste.currentData()
        if jours is None:
            return None
        if jours:
            fin = datetime.combine(datetime.now().date(), time.max)
            return fin - timedelta(days=jours), fin
        debut, fin = self.debut.date(), self.fin.date()
        debut, fin = min(debut, fin), max(debut, fin)
        return (
            datetime.combine(debut.toPython(), time.min),
            datetime.combine(fin.toPython(), time.max),
        )
