# Appendix A screenshots

The 23 PNGs in `Images/Appendix/` show the local application at revision
`706b803` on December 29, 2026. They use synthetic records from `seed_demo`
in an isolated SQLite database. The August captures remain under
`docs/appendix-c/` for comparison.

When refreshing the evidence, check these views against the corresponding
references in Work Completed.

- C01 and C02 show the landing page and public jobs filtered to Electrical.
- C03a, C03b and C03c show the basic profile, starting location and saved
  skills. Open the map explicitly and wait for the tiles to load. The skills
  list is a separate section below the travel settings.
- C04 and C10 show expanded score explanations for the worker and employer.
  Keep the first result and the complete breakdown in view.
- C05a and C05b show the two masonry jobs and their shared gap in Tile Installation.
- C06 and C07 show a completed application with a rating and the generated CV.
- C08, C09 and C11 cover job management, application decisions and a pending employer.
- C12a and C12b show employer verification and unmatched terms in Django administration.
- C13 shows job search in a 390-pixel-wide mobile viewport.
- C14a and C14b show Nepali descriptions of household tasks and garment cutting.
- C15a and C15b cover washing machine repair and a Romanized Nepali description.
- C16a and C16b show a mixed-language worker description and an English job description.

For C14a through C16b, load the extra Nepali aliases with load_nepali_aliases
in the disposable demo after seeding. Keep external AI suggestions off to
reproduce these local results. The ESCO example discussed in Chapter 5 comes
from a separate demonstration.

Use synthetic records only. Keep credentials, tokens, private locations and
personal data out of the captures. Rebuild the report and verify that each
figure link opens the matching appendix image.
