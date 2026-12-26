# Nepali terminology review

**Status: everything here is a machine-written draft. No Nepali text in the app
has been approved by a human reviewer yet.** Record the reviewer and date in the
*Reviewed* column only after a fluent Nepali speaker has approved the term.

The full text is in `frontend/src/i18n/locales/ne/`. After changing a term here,
change every use of it there. How the files work: [LOCALIZATION.md](LOCALIZATION.md).

## Interface terms

| English | Draft Nepali | Question for the reviewer | Reviewed |
|---|---|---|---|
| Worker | कामदार | Respectful enough, or श्रमिक? | |
| Employer | रोजगारदाता | Clear for households that hire one person? | |
| Job / Browse jobs | काम / काम खोज्नुहोस् | काम, or जागिर for full-time posts? | |
| Post a job | काम राख्नुहोस् | Or कामको विज्ञापन गर्नुहोस्? | |
| Application | आवेदन | | |
| Recommendations | सिफारिसहरू | सिफारिस can also suggest personal influence | |
| Opportunity Advisory | अवसर सल्लाह | A literal translation; is the meaning clear? | |
| Match / match score | मिलान / मिलान अङ्क | Natural for "fit between a person and a job"? | |
| Ratings | मूल्याङ्कन | Or रेटिङ? | |
| Profile / Dashboard / CV | प्रोफाइल / ड्यासबोर्ड / सीभी | Loanwords kept; or बायोडाटा for CV? | |
| Home (navigation) | गृहपृष्ठ | | |
| Log in / Log out | लग इन / लग आउट | Loanwords kept | |
| Register | दर्ता | Or खाता खोल्नुहोस् everywhere? | |
| Password | पासवर्ड | Loanword kept | |
| Skill | सीप | | |
| Experience | अनुभव | | |
| Availability | उपलब्धता | Too formal? | |
| Distance / km | दूरी / किमि | | |
| Wage | ज्याला | Also for monthly pay, or तलब? | |
| Fixed (wage) | एकमुष्ट | | |
| Verified / verification | प्रमाणित / प्रमाणीकरण | | |
| Category / subcategory | वर्ग / उपवर्ग | Or श्रेणी? | |
| Full-time / Part-time | पूर्णकालीन / आंशिक समय | | |
| Contract / One-time | करार / एक पटकको काम | | |
| Required (skill) | आवश्यक | | |
| Example (sample content) | नमुना | | |
| Trust & reliability | विश्वास र भरपर्दोपन | | |
| Rs. | रु. | | |

Decisions that need the team, not only a language reviewer:

- **Product name.** The interface uses both "Workforce Matching" and
  "Karmasheel", in Latin letters in both languages. Should Nepali text use
  कर्मशील?
- **Form of address.** The draft uses the polite तपाईं and -नुहोस् forms.

## Occupational terms, for the taxonomy stage

These came up when the merged taxonomy was tested (INT.4). They concern skill
names and search aliases, so **nothing has been changed**: an alias change
affects matching and needs a local embedding index rebuild.

| Term | Today | Question | Decision |
|---|---|---|---|
| "ghans katne" (घाँस काट्ने) | Alias of *Lawn Mowing* | For many people this means cutting fodder. "gai lai ghans katne" already belongs to *Livestock Fodder Cutting*. Which is the usual meaning? | |
| "dhal kholne" (ढल खोल्ने) | Alias of *Drain Unclogging* | Is this the usual phrase for clearing a blocked drain? | |
| "animal fodder chopping" | Alias of *Livestock Fodder Cutting* | Are chopping fodder (कुट्टी काट्ने) and cutting grass one skill or two? | |
| Buffalo milking (भैंसी दुहुने) | No alias; *Dairy Cattle Milking* has only cow terms | Add as an alias of the same skill? | |
| Appliance repair | *Washing Machine Repair* is under Appliance & Electronics; refrigerator and AC work is under Facility & Property Maintenance | Would workers look for these in one place? | |
| "tank cleaning" | Suggested *Stain Removal*, although *Water Tank Cleaning* exists | Add "tank cleaning" as an alias of *Water Tank Cleaning*? | |
