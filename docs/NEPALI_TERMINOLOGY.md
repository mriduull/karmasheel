# Nepali terminology review

**Status: everything here is a machine-written draft. No Nepali text in the app
has been approved by a human reviewer yet.** Record the reviewer and date in the
*Reviewed* column only after a fluent Nepali speaker has approved the term.

Wording follows the [Nepali style](LOCALIZATION.md#nepali-style) guide: everyday
language that workers understand, not literal or formal translation.

The full text is in `frontend/src/i18n/locales/ne/`. After changing a term here,
change every use of it there. How the files work: [LOCALIZATION.md](LOCALIZATION.md).

## Interface terms

| English | Draft Nepali | Question for the reviewer | Reviewed |
|---|---|---|---|
| Worker | कामदार | Respectful enough, or श्रमिक? | |
| Employer | रोजगारदाता | Clear for households that hire one person? | |
| Job / Browse jobs | काम / काम खोज्नुहोस् | काम, or जागिर for full-time posts? | |
| Post a job | काम राख्नुहोस् | Is राख्नुहोस् clear for publishing a job? | |
| Application / Apply | आवेदन / आवेदन दिनुहोस् | | |
| Recommended jobs / workers | तपाईंलाई मिल्ने कामहरू / यो कामलाई मिल्ने कामदार | | |
| Opportunity Advisory | थप काम पाउने सुझाव (थप सुझाव in the navigation) | Does it sound like a promise of work? | |
| Near-miss jobs | थोरै मात्र नपुगेका काम | | |
| Skill gap | सिक्नुपर्ने थप सीप | | |
| Match score | 100 मा कति मिल्छ | Clear under a number such as 98? | |
| Mutual fit | दुवैलाई कति मिल्छ | | |
| Trust & reliability | कति भरपर्दो | Could it sound like a judgement of the person? | |
| Ratings | रेटिङ | | |
| Profile / CV | प्रोफाइल / सीभी | Loanwords kept; or बायोडाटा for CV? | |
| Home (navigation) | होम | | |
| Log in / Log out / Password | लग इन / लग आउट / पासवर्ड | Loanwords kept | |
| Register | खाता खोल्नुहोस् | Could it be mistaken for a bank account? | |
| Skill | सीप | | |
| Required / preferred skills | चाहिने सीप / भए राम्रो सीप | Is the second clearly "not compulsory"? | |
| Experience | अनुभव | | |
| Availability | काम गर्न सक्ने समय | | |
| Preferred work location | काम गर्न चाहेको ठाउँ | | |
| Latitude / Longitude | अक्षांश (Latitude) / देशान्तर (Longitude) | | |
| Distance / km | दूरी / किमि | | |
| Wage | ज्याला | Also for monthly pay, or तलब? | |
| Hourly / daily / monthly / fixed | घण्टाको / दिनको / महिनाको / एकमुष्ट | | |
| Verified / not verified | प्रमाणित / अझै प्रमाणित छैन | | |
| Verification refused | प्रमाणित गरिएन | | |
| Category / subcategory | कामको क्षेत्र / क्षेत्रभित्रको काम | क्षेत्र can also mean a geographic area | |
| Full-time / Part-time | फुल टाइम / पार्ट टाइम | | |
| Contract / One-time | करार / एक पटकको काम | | |
| Job status: active / closed | खुला / बन्द | | |
| Status: applied | आवेदन दिइएको | | |
| Status: shortlisted | पहिलो छनोटमा परेको | Clear that this is not yet a job offer? | |
| Status: contacted | सम्पर्क गरिएको | | |
| Status: hired | काममा लगाइएको | | |
| Status: completed | काम सकिएको | | |
| Status: rejected | छानिएन | Accurate, and kind enough? | |
| Status: withdrawn / cancelled | फिर्ता लिएको / रद्द गरेको | | |
| Send for admin review | हेर्न पठाउने | Clear that a person will look at it? | |
| Save | सेभ गर्नुहोस् | | |
| Example (sample content) | नमुना | | |
| Rs. | रु. | | |
| Verified employer | प्रमाणित रोजगारदाता | | |
| Contact verified | सम्पर्क प्रमाणित | Clear that only the contact was checked, not the skills? | |
| Matches 1 of 2 required skills | चाहिने 2 वटा सीपमध्ये 1 वटा मिल्छ | | |
| Could strengthen your match | अझ राम्ररी मिल्न सक्छ | Does it sound like a promise of work? | |
| Session expired | लग इनको समय सकियो | | |

Decisions that need the team, not only a language reviewer:

- **Product name.** The interface uses both "Workforce Matching" and
  "Karmasheel", in Latin letters in both languages. Should Nepali text use
  कर्मशील?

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
