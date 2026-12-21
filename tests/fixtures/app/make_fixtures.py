"""Synthetic fixtures for the application acceptance run (scripts/verification/app_acceptance.py) and for
manual trials of the application. Everything here is invented: the policies, the issuing body and every
comment. No real consultation data is used.

    python tests/fixtures/app/make_fixtures.py          # (re)writes the files next to this script

Files:
  community_solar_rules.pdf      a genuine text-based PDF (2 pages, 5 numbered sections)
  community_solar_feedback.csv   UTF-8, comma separated, non-standard column names, 52 data rows of which
                                 4 are invalid on purpose (blank text, repeated id, unknown section, over-long
                                 language) and 2 repeat another row's text under a new id
  library_hours_feedback.csv     Windows-1252, semicolon separated, 10 rows, for a second consultation
"""
from __future__ import annotations

import csv
import io
from pathlib import Path

HERE = Path(__file__).resolve().parent

POLICY_TITLE = "Draft Community Solar Cooperatives (Registration) Rules, 2026"
POLICY_PAGES = [
    [
        "SYNTHETIC TEST DOCUMENT - not a real policy. Issued by the fictional Example Energy Board.",
        "",
        POLICY_TITLE,
        "",
        "Section 1. Short title and commencement",
        "These rules may be called the Community Solar Cooperatives (Registration) Rules, 2026.",
        "They come into force ninety days after their final publication.",
        "",
        "Section 2. Registration of cooperatives",
        "A group of at least ten households may register a community solar cooperative.",
        "The application shall be filed online with proof of address for every member household.",
        "The registrar shall decide on each application within thirty working days.",
        "",
        "Section 3. Annual filing requirements",
        "Every registered cooperative shall file an annual return with audited accounts,",
        "the list of member households and the energy generated during the year.",
        "Cooperatives with fewer than fifty members may file a simplified return.",
    ],
    [
        "Section 4. Fees and penalties",
        "The registration fee is five thousand rupees for each cooperative.",
        "A late annual return attracts a penalty of five hundred rupees for each day of delay,",
        "subject to a maximum of one lakh rupees.",
        "",
        "Section 5. Grievance redressal",
        "A member may appeal any decision of the registrar to the appellate officer within sixty days.",
        "The appellate officer shall dispose of the appeal within forty-five days.",
    ],
]

# (record id, text, language, received date, section) -- section is the section's number as written by
# a fictional data-entry clerk; the import maps it to the uploaded document's sections.
FEEDBACK: list[tuple[str, str, str, str, str]] = [
    ("CS-001", "I fully support these rules. Letting ten households register a cooperative will bring cheap clean power to our village.", "en", "2026-11-02", "2"),
    ("CS-002", "Excellent initiative. The online application will save many trips to the district office.", "en", "2026-11-02", "2"),
    ("CS-003", "The penalty of five hundred rupees per day is far too harsh for small volunteer groups. Please reduce it.", "en", "2026-11-03", "4"),
    ("CS-004", "We oppose the daily late fee. Volunteer treasurers will be ruined by a single delayed return.", "en", "2026-11-03", "4"),
    ("CS-005", "A registration fee of five thousand rupees is too high for poor households. Make it free for small cooperatives.", "en", "2026-11-03", "4"),
    ("CS-006", "Thirty working days for registration is reasonable and I welcome the deadline on the registrar.", "en", "2026-11-04", "2"),
    ("CS-007", "Annual audited accounts are expensive. Small cooperatives cannot afford a chartered accountant every year.", "en", "2026-11-04", "3"),
    ("CS-008", "Please clarify whether rented homes count as member households for the ten household minimum.", "en", "2026-11-04", "2"),
    ("CS-009", "The simplified return for cooperatives under fifty members is a sensible and welcome relief.", "en", "2026-11-05", "3"),
    ("CS-010", "Strongly oppose the requirement to submit proof of address for every household; it excludes migrant workers.", "en", "2026-11-05", "2"),
    ("CS-011", "Great step for climate action. Our town is ready to form a cooperative as soon as the rules are notified.", "en", "2026-11-05", ""),
    ("CS-012", "The penalty cap of one lakh rupees could still bankrupt a small cooperative. Lower the cap to ten thousand.", "en", "2026-11-06", "4"),
    ("CS-013", "Sixty days to appeal is fair, but the appellate officer should be independent of the registrar.", "en", "2026-11-06", "5"),
    ("CS-014", "Forty-five days for the appeal decision is too slow when power supply is at stake.", "en", "2026-11-06", "5"),
    ("CS-015", "These rules are a bureaucratic burden. Remove the annual return entirely for groups under twenty households.", "en", "2026-11-07", "3"),
    ("CS-016", "I support the rules but the fee should be waived for cooperatives run by women self help groups.", "en", "2026-11-07", "4"),
    ("CS-017", "Why must the energy generated be reported every year? Metering data is already with the distribution company.", "en", "2026-11-07", "3"),
    ("CS-018", "This is a progressive policy and the ninety day commencement period gives enough time to prepare.", "en", "2026-11-08", "1"),
    ("CS-019", "Ninety days is too short. Rural cooperatives need at least six months to collect documents.", "en", "2026-11-08", "1"),
    ("CS-020", "The daily penalty is unjust and disproportionate. A flat late fee would be fairer.", "en", "2026-11-08", "4"),
    ("CS-021", "Online-only filing excludes villages without internet. Allow paper applications at the block office.", "en", "2026-11-09", "2"),
    ("CS-022", "Very happy with the draft. Clean energy cooperatives will reduce our electricity bills.", "en", "2026-11-09", ""),
    ("CS-023", "The registrar must give written reasons when an application is rejected.", "en", "2026-11-09", "2"),
    ("CS-024", "Audit requirements are needed to prevent fraud. I support keeping audited accounts mandatory.", "en", "2026-11-10", "3"),
    ("CS-025", "Please publish a model annual return form along with the final rules.", "en", "2026-11-10", "3"),
    ("CS-026", "Five thousand rupees as fee is acceptable if the registration is valid for life.", "en", "2026-11-10", "4"),
    ("CS-027", "We reject these rules in their current form; the penalties will discourage community energy projects.", "en", "2026-11-11", "4"),
    ("CS-028", "An appeal should also be possible online, not only in person.", "en", "2026-11-11", "5"),
    ("CS-029", "The definition of household is missing. Is a joint family one household or several?", "en", "2026-11-11", "2"),
    ("CS-030", "Wonderful policy. Thank you for consulting citizens before finalising it.", "en", "2026-11-12", ""),
    ("CS-031", "The late fee of five hundred rupees each day will hurt honest cooperatives that miss a date by mistake.", "en", "2026-11-12", "4"),
    ("CS-032", "Cooperatives should be allowed to file the annual return in Hindi and other regional languages.", "en", "2026-11-12", "3"),
    ("CS-033", "Strongly support. Solar cooperatives create local jobs for electricians and installers.", "en", "2026-11-13", ""),
    ("CS-034", "Contact me at volunteer.treasurer@example.org or 9876543210 if you need examples of our accounts.", "en", "2026-11-13", "3"),
    ("CS-035", "=SUM(A1:A2) is how the penalty seems to be calculated; please publish the exact formula used.", "en", "2026-11-13", "4"),
    ("CS-036", "यह नियम गाँव के लिए बहुत अच्छे हैं, हम इनका समर्थन करते हैं।", "hi", "2026-11-14", "2"),
    ("CS-037", "प्रतिदिन पाँच सौ रुपये का जुर्माना बहुत अधिक है, इसे कम किया जाए।", "hi", "2026-11-14", "4"),
    ("CS-038", "पंजीकरण शुल्क गरीब परिवारों के लिए बहुत ज़्यादा है।", "hi", "2026-11-14", "4"),
    ("CS-039", "The rules ignore battery storage. Please include storage systems in the definition of a solar project.", "en", "2026-11-15", "1"),
    ("CS-040", "The cricket match yesterday was fantastic, what a final over.", "en", "2026-11-15", ""),
    ("CS-041", "The penalty of five hundred rupees per day is far too harsh for small volunteer groups. Please reduce it.", "en", "2026-11-15", "4"),
    ("CS-042", "Excellent initiative. The online application will save many trips to the district office.", "en", "2026-11-16", "2"),
    ("CS-043", "Members should be able to see the cooperative's annual return, so transparency improves.", "en", "2026-11-16", "3"),
    ("CS-044", "I am neutral on the fee but the appeal timeline needs to be shorter.", "en", "2026-11-16", "5"),
    ("CS-045", "Registration within thirty days is welcome; the current process takes over a year.", "en", "2026-11-17", "2"),
    ("CS-046", "The penalty structure punishes poor communities. Withdraw section four and consult again.", "en", "2026-11-17", "4"),
    ("CS-047", "Please add a provision for cooperatives to sell surplus power to neighbours.", "en", "2026-11-17", ""),
    ("CS-048", "Overall a balanced draft; minor changes to fees would make it excellent.", "en", "2026-11-18", ""),
    # deliberately invalid rows -- each must be rejected with a line-specific message
    ("CS-049", "   ", "en", "2026-11-18", "2"),                                                        # blank text
    ("CS-010", "A second comment that reuses an earlier reference number by mistake.", "en", "2026-11-18", ""),  # repeated id
    ("CS-051", "This comment refers to a section that the document does not have.", "en", "2026-11-18", "9"),  # unknown section
    ("CS-052", "This row has an impossible language code typed into the language column.", "english-as-spoken-in-the-north", "2026-11-18", ""),
]
INVALID_ROWS = 4
REPEATED_TEXT_ROWS = 2  # CS-041 repeats CS-003, CS-042 repeats CS-002

LIBRARY: list[tuple[str, str, str]] = [
    ("L1", "Opening the library until 9 pm on weekdays would help students who work during the day.", "en"),
    ("L2", "Sunday opening is a great idea – our children can read at the café corner.", "en"),
    ("L3", "Longer hours will need more staff; please do not overwork the existing librarians.", "en"),
    ("L4", "I oppose closing the branch library on Mondays; elderly readers depend on it.", "en"),
    ("L5", "Please keep the reading room open during exam season until midnight.", "en"),
    ("L6", "The new timings are confusing. Publish them clearly on the notice board.", "en"),
    ("L7", "Excellent proposal, fully supported by our residents' association.", "en"),
    ("L8", "Extended hours are a waste of electricity; very few people visit after 7 pm.", "en"),
    ("L9", "Could the children's section open earlier on Saturdays?", "en"),
    ("L10", "I support the change but security staff must be present in the evenings.", "en"),
]


def policy_pdf() -> bytes:
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    buf = io.BytesIO()
    with PdfPages(buf, metadata={"Title": POLICY_TITLE, "Creator": "PolicyLens synthetic fixtures",
                                 "CreationDate": None}) as pdf:
        for lines in POLICY_PAGES:
            fig = plt.figure(figsize=(8.27, 11.69))
            for i, line in enumerate(lines):
                fig.text(0.07, 0.93 - i * 0.035, line, fontsize=10)
            pdf.savefig(fig)
            plt.close(fig)
    return buf.getvalue()


def feedback_csv() -> bytes:
    out = io.StringIO(newline="")
    w = csv.writer(out)
    w.writerow(["Ref No", "Feedback Text", "Lang", "Received On", "Clause"])
    w.writerows(FEEDBACK)
    return out.getvalue().encode("utf-8")


def library_csv() -> bytes:
    out = io.StringIO(newline="")
    w = csv.writer(out, delimiter=";")
    w.writerow(["id", "comment", "language"])
    w.writerows(LIBRARY)
    return out.getvalue().encode("cp1252")


def write_all(target: Path = HERE) -> dict[str, Path]:
    files = {"pdf": target / "community_solar_rules.pdf", "csv": target / "community_solar_feedback.csv",
             "csv2": target / "library_hours_feedback.csv"}
    files["pdf"].write_bytes(policy_pdf())
    files["csv"].write_bytes(feedback_csv())
    files["csv2"].write_bytes(library_csv())
    return files


if __name__ == "__main__":
    for name, path in write_all().items():
        print(f"{name}: {path} ({path.stat().st_size:,} bytes)")
