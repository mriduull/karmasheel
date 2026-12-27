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
| Usual starting location for work | काममा जान प्रायः निस्कने ठाउँ | | wording approved by the project owner, 2026-12-27 |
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
| CV: Professional Summary | छोटो परिचय | | |
| CV: Contact verification | सम्पर्कको जाँच | | |
| CV: Work Details | कामको विवरण | Could it be read as a list of past jobs? | |
| CV: Average rating | औसत रेटिङ | Is औसत understood? | |
| CV: Expected wage | चाहेको ज्याला | Polite enough on a document for employers? | |
| CV: Preferred travel radius | काममा जान सक्ने दूरी | | |
| CV summary: Worker with 4 years of experience in electrical work, skilled in ... | 4 वर्षको अनुभव भएको कामदार। कामको क्षेत्र: ...। जानेका काम: ...। | Natural enough as a list of short sentences? | |
| CV summary: currently available / not available for new work | अहिले काम गर्न सक्ने। / अहिले नयाँ काम गर्न नसक्ने। | | |
| Session expired | लग इनको समय सकियो | | |
| I can travel to this workplace (button) | म यो ठाउँमा आउजाउ गर्न सक्छु | Clear that it means daily travel, and that the employer will see it? | |
| Withdraw my confirmation | पक्का गरेको कुरा फिर्ता लिनुहोस् | | |
| Confirmed / not confirmed (employer) | कामदारले पक्का गर्नुभएको छ / पक्का गरिएको छैन | Does "not confirmed" sound like a refusal? It must not. | |
| Workplace or employer changed, confirmation ended | यो कामको ठाउँ वा रोजगारदाता बदलिएको छ, त्यसैले तपाईंले पहिले पक्का गरेको कुरा हट्यो | | |
| Notice about confirming a commute (`commute_confirmation_notice`) | यो काम गर्ने ठाउँसम्म आउजाउ गर्न सक्नुहुन्छ भने ... | Clear that it is voluntary and separate from Geoapify? Read the whole text in `server.ts` | |
| Notice about routing (`commute_consent_notice`, changed) | रोजगारदाताले यसबाट केही देख्दैनन् | Read the whole text again | |
| Notice before searching from a place (`road_browse_notice`) | बाटोको दूरी हेरेर नजिकको काम खोज्दा ... | Clear that an outside company gets the place? Read the whole text in `server.ts` | |
| Why a distance is unknown (`commute_state_...`, 13 texts) | दूरी थाहा भएन / दूरी निकाल्न सकिएन | Clear that the distance is unknown and not that the job is far away or unsuitable? | |
| How much was checked (`commute_ranking_...`, 4 texts) | केही काम मात्र हेरियो | | |
| Distance search refused or off (`query_distance_needs_profile`, `road_browse_off`) | अहिले बाटोको दूरी हेरेर काम खोज्न मिल्दैन | | |
| Among the jobs checked (`advisory_learn_skill_checked`) | हेरिएका काममध्ये | | |
| By road | बाटो हुँदै ... किमि | Is it clear that this follows the roads and is not a straight line? | |
| about N minutes without traffic | जाम नहुँदा करिब ... मिनेट | Clear that it is only an estimate? | |
| Away in a straight line | सिधा नाप्दा ... किमि टाढा | Is सिधा नाप्दा understood as different from बाटो हुँदै? | |
| Road distance known / not known (groups) | बाटोको दूरी थाहा भएका काम / थाहा नभएका काम | Clear that the second group is not worse? | |
| Less exact distance; close to the limit | दूरी अलि फरक हुन सक्छ / दूरीको छेउछाउमै पर्छ |  | |
| Jobs not checked; jobs farther than chosen | दूरी नहेरिएका काम / छानेको दूरीभन्दा टाढाका काम |  | |
| out of 100, distance not counted / travel not counted | 100 मा, दूरी नजोडी / 100 मा, आउजाउ नजोडी | Clear that something is left out of the number? | |
| Mutual fit, travel not counted | यसमा आउजाउ जोडिएको छैन |  | |
| How you travel | काममा केमा जानुहुन्छ | Natural for walking too? | |
| On foot / bicycle / motorcycle or scooter / car / public transport | हिँडेर / साइकलमा / मोटरसाइकल वा स्कुटरमा / कारमा / बस वा अरू सार्वजनिक सवारीमा |  | |
| **Consent:** I agree / Withdraw my agreement | म सहमत छु / सहमति फिर्ता लिनुहोस् | Is सहमति familiar enough? People decide by these words | |
| **Consent status:** agreed, not agreed, withdrawn, notice changed | सहमति दिनुभएको छ / दिनुभएको छैन / फिर्ता लिनुभयो / जानकारी बदलिएको छ | Read all texts under `consent` in `commute.ts` | |
| Consent is only for the saved location | यो प्रोफाइलमा सेभ गरेको ठाउँका लागि मात्र हो | Clear that searching from another place is asked for separately? | |
| Search by road distance | बाटोको दूरी हेरेर खोज्नुहोस् | Short enough for a button? | |
| My saved location / Another place | प्रोफाइलमा सेभ गरेको ठाउँ / अर्को ठाउँ |  | |
| Used only for this search | यही खोजीका लागि मात्र हो |  | |
| The map and place search use outside services | नक्सा हेर्न र ठाउँ खोज्न बाहिरी सेवा प्रयोग हुन्छ | Clear what the services can see? | wording approved by the project owner, 2026-12-27 |
| Not filtered by distance; road distances failed | दूरी हेरेर छानिएको होइन / बाटोको दूरी निकाल्न सकिएन | Clear that the list below is not the result of the search? | |
| Travel to this workplace; your travel confirmations | यो ठाउँमा आउजाउ / तपाईंले आउजाउ गर्न सक्छु भनेका काम |  | |
| Current workplace could not be loaded, confirm after it has (`commute.confirmation.unavailable`) | काम गर्ने ठाउँको अहिलेको विवरण देखाउन सकिएन | Clear that nothing was confirmed yet? | |
| Example on the start page: a road distance is shown only when it is known (`landing.explained.note`, `landing.matchline.distance`) | बाटोको दूरी थाहा भएको बेला मात्र देखाइन्छ | | |
| May change once the road distance is known | बाटोको दूरी थाहा भएपछि यो बदलिन सक्छ |  | |
| Saved location, for how far jobs are (`profile.worker.locationHint`); of an employer (`profile.employer.locationHint`) | राख्दा काम कति टाढा छ, निकाल्न सजिलो हुन्छ / राख्दा प्रोफाइल पूरा हुन्छ | Changed | |
| Location not found or not offered by the browser (`jobs.filter`) | नक्सामा ठाउँ छान्नुहोस्, वा सबै काम हेर्नुहोस् | Changed | |

The texts of the pages for road distances and confirmations are all in `frontend/src/i18n/locales/ne/commute.ts`. **All
of them are drafts**, not only those listed above. So are the texts changed in the same phase in `jobs.ts`,
`landing.ts`, `match.ts`, `profile.ts` and `recommendations.ts`, where distance is no longer promised for
employers or for the ordinary list. In the two notices about places, only the digits were changed to 100 and 1.

In the administration (all texts: `backend/locale/ne/LC_MESSAGES/django.po`, about
480, and `djangojs.po`, about 75; **all are drafts**):

| English | Draft Nepali | Question for the reviewer | Reviewed |
|---|---|---|---|
| Administration | व्यवस्थापन | Or प्रशासन? | |
| Taxonomy | काम र सीपको सूची | | |
| Unmatched skill term | नमिलेको सीपको शब्द | Clear that no skill was found for it? | |
| Skill alias | सीपको अर्को नाम | | |
| Dataset alias | फाइलबाट आएको अर्को नाम | | |
| Resolved / Rejected | सीप छानिएको / अस्वीकार गरिएको | Rejected is used for terms, mappings and employers. Fits all three? | |
| Pending | जाँच्न बाँकी | | |
| Mark selected employers as rejected | छानिएका रोजगारदातालाई अस्वीकार गर्नुहोस् | Clear that this decides about verification only? | |
| ESCO mapping | ESCO को जोडी | Is जोडी understood as a link between two lists? | |
| Staff status / superuser status | कर्मचारी / सबै अधिकार भएको | | |

Decisions that need the team, not only a language reviewer:

- **Product name.** The interface uses both "Workforce Matching" and
  "Karmasheel", in Latin letters in both languages. Should Nepali text use
  कर्मशील?

## Category and skill names

Nepali names for all 15 categories, 61 subcategories and 376 skills are in
`backend/taxonomy/data/taxonomy_ne.json`. **All 452 are drafts**, not only the
ones listed below. They are for display only; how to change and load them:
[LOCALIZATION.md](LOCALIZATION.md#category-and-skill-names).

How they were worded:

- Names say what the person does, mostly with a verb: पाइप जडान, गाडी चलाउने.
- Trade words and loanwords people use at work are kept: टायल, प्लास्टर, वेल्डिङ,
  सर्किट ब्रेकर.
- Different skills keep different names, even when they are close: *Pattern
  Cutting* and *Garment Cutting*, *Physical Therapy Assistance* and *Physiotherapy
  Exercise Assistance*. No two names at one level are the same.
- Care and health names say सहयोग where the English says assistance or support, so
  that they do not suggest a professional qualification.

Specialized or ambiguous names that need a decision first:

| English | Draft Nepali | Question for the reviewer | Reviewed |
|---|---|---|---|
| Cement Rendering | सिमेन्टको बाहिरी लेप लगाउने | Rendering is close to plastering. Is this the usual way to tell them apart? | |
| Door And Window Framing | झ्यालढोकाको चौकोस बनाउने | Is चौकोस understood everywhere, and does it cover fitting the frame as well as making it? | |
| Steel Fixing | ढलानको डन्डी बाँध्ने | Steel fixing means tying reinforcement rods. Is डन्डी the word used on site, or रड or छड? | |
| Epoxy Flooring | इपोक्सी भुइँ बनाउने | Is इपोक्सी known, or does it need an explanation? | |
| Vitrified Tile Cutting | भिट्रिफाइड टायल काट्ने | Is भिट्रिफाइड the word tile workers use? | |
| Gutter Installation | छानाको पानी बग्ने डुँड जडान | Is डुँड the usual word for a roof gutter, or गटर? | |
| Roof Truss Assembly | छानाको ट्रस जोड्ने | Is ट्रस understood, or is there a carpenters' word for the roof frame? | |
| Scaffolding & Formwork | खट र फर्माको काम | Is खट the usual word for scaffolding, or मचान or स्काफोल्डिङ? | |
| Concrete Formwork Assembly | ढलानको फर्माका भाग जोड्ने | The English taxonomy also lists Shuttering And Formwork. Is the difference clear to workers? | |
| Site Safety Rigging | निर्माण ठाउँमा सुरक्षा डोरी र सामान जडान | Rigging has no everyday Nepali word. Does this describe the work? | |
| Restaurant Line Cooking | रेस्टुरेन्टको भान्सामा पकाउने काम | A line cook runs one station of a restaurant kitchen. Is a more exact name used in Nepal? | |
| Gas Refilling Assistance | कुलिङ ग्यास भर्न सहयोग | The English only says gas refilling. It is read as AC and fridge gas because of its group. Correct? | |
| Vital Signs Monitoring | प्रेसर, ज्वरो र नाडी जाँच्ने | Vital signs can include breathing and oxygen. Is this list enough, and does it avoid implying a medical qualification? | |
| Basic Nursing Support | सामान्य नर्सिङमा सहयोग | Must not suggest that the worker is a qualified nurse. Is सहयोग clear enough? | |
| Special Needs Support | विशेष आवश्यकता भएकालाई सहयोग | Is this phrase respectful and understood? | |
| Physical Therapy Assistance | फिजिकल थेरापीमा सहयोग | The taxonomy also has Physiotherapy Exercise Assistance. Is there a real difference in Nepal? | |
| Foot Reflexology | पैतालाको रिफ्लेक्सोलोजी | Is रिफ्लेक्सोलोजी known, or would पैताला मालिस be understood without losing the difference? | |
| Pattern Cutting | लुगाको ढाँचा (प्याटर्न) काट्ने | Must stay different from Garment Cutting. Do tailors say प्याटर्न or फर्मा? | |
| Suit Stitching | सुट सिलाउने | Suit may mean कोट-पाइन्ट or कुर्ता-सुरुवाल. Which is meant? | |
| Dairy Cattle Milking | गाई दुहुने | The skill is dairy cattle. Should buffalo (भैंसी) be named too? | |

## Occupational terms, for search aliases

These came up when the merged taxonomy was tested (INT.4). They concern skill
names and search aliases, so **nothing has been changed**: an alias change
affects matching and needs a local embedding index rebuild. The Nepali aliases
(`backend/taxonomy/data/skill_aliases_ne.json`) avoid these phrases: they are in
its `review` list, with the other phrases that need a decision.

| Term | Today | Question | Decision |
|---|---|---|---|
| "ghans katne" (घाँस काट्ने) | Alias of *Lawn Mowing* | For many people this means cutting fodder. "gai lai ghans katne" already belongs to *Livestock Fodder Cutting*. Which is the usual meaning? | |
| "dhal kholne" (ढल खोल्ने) | Alias of *Drain Unclogging* | Is this the usual phrase for clearing a blocked drain? | |
| "animal fodder chopping" | Alias of *Livestock Fodder Cutting* | Are chopping fodder (कुट्टी काट्ने) and cutting grass one skill or two? | |
| Buffalo milking (भैंसी दुहुने) | No alias; *Dairy Cattle Milking* has only cow terms | Add as an alias of the same skill? | |
| Appliance repair | *Washing Machine Repair* is under Appliance & Electronics; refrigerator and AC work is under Facility & Property Maintenance | Would workers look for these in one place? | |
| "tank cleaning" | Suggested *Stain Removal*, although *Water Tank Cleaning* exists | Add "tank cleaning" as an alias of *Water Tank Cleaning*? | |
