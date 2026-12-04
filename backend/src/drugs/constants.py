from enum import StrEnum


class DrugModality(StrEnum):
    """High-level therapeutic modality classification."""

    SMALL_MOLECULE = "SMALL_MOLECULE"
    MONOCLONAL_ANTIBODY = "MONOCLONAL_ANTIBODY"
    BISPECIFIC = "BISPECIFIC"
    ADC = "ADC"
    PROTAC = "PROTAC"
    CELL_THERAPY = "CELL_THERAPY"
    VACCINE = "VACCINE"
    NUCLEIC_ACID = "NUCLEIC_ACID"
    OTHER = "OTHER"


class SequenceType(StrEnum):
    """Biological macromolecule sequence type."""

    AMINO_ACID = "AMINO_ACID"
    NUCLEOTIDE = "NUCLEOTIDE"
    CDR_H3 = "CDR_H3"


class SequenceEntityType(StrEnum):
    """Entity kind owning a biological sequence record."""

    DRUG = "DRUG"
    TARGET = "TARGET"


class EntityType(StrEnum):
    """Canonical entity types participating in alias resolution and doc links."""

    DRUG = "DRUG"
    TARGET = "TARGET"
    INDICATION = "INDICATION"
    ORGANIZATION = "ORGANIZATION"


class AliasType(StrEnum):
    """Classification of an entity alias."""

    CODE_NAME = "CODE_NAME"
    INN = "INN"
    BRAND = "BRAND"
    ZH_NAME = "ZH_NAME"
    SYNONYM = "SYNONYM"


class OrgRole(StrEnum):
    """Organization role in a drug asset's lifecycle."""

    ORIGINATOR = "ORIGINATOR"
    LICENSEE = "LICENSEE"
    CO_DEVELOPER = "CO_DEVELOPER"
    SPONSOR = "SPONSOR"


class ReviewStatus(StrEnum):
    """Human-in-the-loop verification status."""

    AUTO = "AUTO"
    PENDING = "PENDING"
    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"


class ErrorCode(StrEnum):
    """Domain error codes for the drugs domain."""

    DRUG_NOT_FOUND = "DRUG_NOT_FOUND"
    TARGET_NOT_FOUND = "TARGET_NOT_FOUND"


DRUG_INTERVENTION_TYPES: frozenset[str] = frozenset({"DRUG", "BIOLOGICAL", "COMBINATION_PRODUCT"})

EXCLUDED_INTERVENTION_TERMS: frozenset[str] = frozenset(
    {
        "placebo",
        "placebo oral tablet",
        "matching placebo",
        "saline",
        "normal saline",
        "0.9% sodium chloride",
        "sodium chloride",
        "standard of care",
        "soc",
        "best supportive care",
        "bsc",
        "observation",
        "no intervention",
        "sham",
        "vehicle",
        "sugar pill",
        "control",
        "active comparator",
        "chemotherapy",
        "immunotherapy",
        "radiation",
        "surgery",
    }
)

PHASE_PRIORITY: dict[str, int] = {
    "EARLY_PHASE1": 1,
    "PHASE1": 2,
    "PHASE1/PHASE2": 3,
    "PHASE2": 4,
    "PHASE2/PHASE3": 5,
    "PHASE3": 6,
    "PHASE4": 7,
    "APPROVED": 8,
}

_ADC_SUFFIXES = (
    "deruxtecan",
    "vedotin",
    "govitecan",
    "emtansine",
    "ozogamicin",
    "mafodotin",
    "soravtansine",
    "tesirine",
    "ravtansine",
    "mertansine",
    "pasudotox",
)

_SMALL_MOLECULE_SUFFIXES = (
    "tinib",
    "ciclib",
    "parib",
    "zomib",
    "lisib",
    "rafenib",
    "metinib",
    "sertib",
    "lutamide",
    "platin",
    "rubicin",
    "taxel",
    "tecan",
    "stat",
    "degib",
    "clax",
    "imod",
    "nib",
)


def higher_phase(current: str | None, candidate: str | None) -> str | None:
    """Return whichever clinical/regulatory phase is more advanced."""
    if not candidate:
        return current
    if not current:
        return candidate
    if PHASE_PRIORITY.get(candidate, 0) > PHASE_PRIORITY.get(current, 0):
        return candidate
    return current


def infer_modality(
    name: str,
    intervention_type: str | None = None,
    chembl_type: str | None = None,
) -> DrugModality:
    """Infer drug modality from INN/name patterns, intervention type, or ChEMBL molecule type."""
    lower = name.strip().lower()

    if any(
        token in lower for token in ("car-t", "car t", "tcr-t", "til ", "nk cell", "cell therapy")
    ):
        return DrugModality.CELL_THERAPY
    if any(token in lower for token in ("mrna-", "mrna ", "vaccine", "vax")):
        return DrugModality.VACCINE
    if any(token in lower for token in ("protac", "degrader")):
        return DrugModality.PROTAC
    if any(token in lower for token in ("sirna", "aso ", "antisense", "oligonucleotide")):
        return DrugModality.NUCLEIC_ACID
    if any(suffix in lower for suffix in _ADC_SUFFIXES) or "adc" in lower.split():
        return DrugModality.ADC
    if "bispecific" in lower or any(
        lower.endswith(suffix) for suffix in ("tamab", "mig", "tebentafusp")
    ):
        return DrugModality.BISPECIFIC
    if any(token in lower for token in ("mab", "cept")):
        return DrugModality.MONOCLONAL_ANTIBODY
    if any(lower.endswith(suffix) for suffix in _SMALL_MOLECULE_SUFFIXES):
        return DrugModality.SMALL_MOLECULE

    if chembl_type:
        ct = chembl_type.lower()
        if "antibody" in ct:
            return DrugModality.MONOCLONAL_ANTIBODY
        if "small molecule" in ct:
            return DrugModality.SMALL_MOLECULE
        if "oligonucleotide" in ct:
            return DrugModality.NUCLEIC_ACID

    if intervention_type == "BIOLOGICAL":
        return DrugModality.MONOCLONAL_ANTIBODY
    if intervention_type == "DRUG":
        return DrugModality.SMALL_MOLECULE
    return DrugModality.OTHER
