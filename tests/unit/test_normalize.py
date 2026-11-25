from backend.schemas.forms import FieldOption
from backend.services.normalize import (
    classify,
    detect_money_unit,
    match_option,
    money_to_units,
    normalize_phone,
    years_for_field,
)


def opts(*labels):
    return [FieldOption(label=x) for x in labels]


def test_classify_core_and_sensitive():
    assert classify("First Name *")[0] == "first_name"
    assert classify("Family Name")[0] == "last_name"
    assert classify("Expected CTC (in LPA)") == ("salary_expected", "volatile")
    assert classify("What is your notice period?") == ("notice_period", "volatile")
    assert classify("Gender")[1] == "sensitive"
    assert classify("Do you have a disability?")[1] == "sensitive"
    assert classify("I agree to the Privacy Policy")[1] == "declaration"
    assert classify("I hereby certify that the information is true and correct")[1] == "declaration"
    assert classify("Password")[1] == "credential"
    assert classify("Enter the verification code")[1] == "credential"
    assert classify("Resume", ftype="file")[0] == "resume"
    assert classify("Which city would you prefer?")[0] == "preferred_location"
    assert classify("Totally novel question about llamas")[0] is None


def test_match_option_never_guesses():
    assert match_option("Yes", opts("Please select", "Yes", "No")) == "Yes"
    assert match_option("yes, I am", opts("Yes", "No")) == "Yes"
    assert match_option("mobile", opts("Mobile", "Landline")) == "Mobile"
    assert match_option("Mumbai", opts("Pune", "Bengaluru")) is None
    assert match_option("B.Com", opts("Bachelor of Commerce", "MBA")) is None, "no fuzzy jump between degree names"


def test_years_bands_floor_not_round_up():
    o = opts("0-1 years", "1-3 years", "3-5 years", "5+ years")
    assert years_for_field(2.5, "Total experience", o) == "1-3 years"
    assert years_for_field(2.9, "Total experience", o) == "1-3 years"
    assert years_for_field(5.0, "Total experience", o) == "5+ years"
    assert years_for_field(2.5, "Years of experience", []) == "2"
    assert years_for_field(2.5, "Experience in months", []) == "30"


def test_money_and_phone():
    assert detect_money_unit("Expected CTC (in LPA)") == "lakh"
    assert money_to_units(1200000, "lakh") == "12"
    assert money_to_units(1250000, "lakh") == "12.5"
    assert money_to_units(1200000, "rupees") == "1200000"
    assert normalize_phone("90000 00001", "+91") == "9000000001"
    assert normalize_phone("919000000001", "+91") == "9000000001"
    assert normalize_phone("9000000001", "+91", "e164") == "+919000000001"
