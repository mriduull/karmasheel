# Quality-v6 draft r2 human-review table

Status: **pending human review**. English meanings are reviewer aids, not
authoritative translations. Skill/occupation evidence is always a literal
substring or, where noted `full sentence`, the complete source sentence.
`—` means explicitly annotated empty; `?` requires adjudication.

| ID | Original input → English meaning | Context | Skills; evidence; assertion; canonical ID | Occupation interpretation | Experience / qualification | Unresolved decision and correction rationale |
|---|---|---|---|---|---|---|
| en-01 | I work as an electrician and install house wiring. → same | Worker | House Wiring; “install house wiring”; ability; 2 | Electrician explicit identity | — / — | Confirm action phrase equivalence. |
| en-02 | I have three years of experience cooking Nepali food. → same | Worker | Nepali Cuisine Cooking; “cooking Nepali food”; ability; 87 | Cook inference allowed, not identity | 3 years / — | Confirm cuisine concept scope. |
| en-03 | We need a carpenter who can build wooden furniture. → same | Employer | Furniture Making; “build wooden furniture”; required; 41 | Carpenter target occupation | — / — | Corrected worker-identity conflation. |
| en-04 | I repair motorcycles and diagnose engine faults. → same | Worker | Motorcycle repair; engine diagnosis; literal clauses; abilities; gaps | Mechanic inference allowed | — / — | Whether activity constitutes experience object. |
| en-05 | Required: commercial driving licence. First aid is preferred. → same | Employer | First Aid; “First aid”; preferred; 181 | — | — / commercial driving licence required | Licence removed from driving-ability ground truth. |
| en-06 | I paint interior walls and mix colours. → same | Worker | Wall Painting 34; colour mixing gap; literal clauses; abilities | Painter inference allowed | — / — | Colour-mixing taxonomy coverage. |
| en-07 | A plumber is needed to fit water pipes and repair leaks. → same | Employer | Pipe Fitting 6; Leak Repair 7; literal clauses; required | Plumber target occupation | — / — | Corrected target/identity distinction. |
| en-08 | I completed grade ten and have worked in masonry for two years. → same | Worker | Masonry; “masonry”; ability/activity; gap | Mason inference allowed | 2 years / grade ten | Whether masonry is separately asserted as possessed skill. |
| en-09 | I operate a sewing machine and alter clothes. → same | Worker | Sewing Handling 324; Clothing Alteration 327; literal clauses; abilities | Tailor inference allowed | — / — | Seamstress/tailor suggestion policy. |
| en-10 | The cleaner must disinfect rooms; laundry experience is optional. → same | Employer | Room disinfection gap required; laundry ambiguous preferred | Cleaner target occupation | laundry experience preferred / — | Laundry concept granularity. |
| ne-01 | म बिजुली मिस्त्री हुँ र घरको तार जडान गर्छु। → I am an electrician and install house wiring. | Worker | House Wiring; “घरको तार जडान गर्छु”; ability; 2 | Electrician explicit identity | — / — | Translation review. |
| ne-02 | म नेपाली खाना पकाउँछु। → I cook Nepali food. | Worker | Nepali Cuisine Cooking; full sentence; ability; 87 | Cook inference allowed | — / — | Ability is not occupation identity. |
| ne-03 | काठको फर्निचर बनाउन सक्ने सिकर्मी चाहियो। → A carpenter able to make wooden furniture is wanted. | Employer | Furniture Making; “काठको फर्निचर बनाउन सक्ने”; required; 41 | Carpenter target occupation | — / — | Corrected target/identity distinction. |
| ne-04 | म मोटरसाइकल मर्मत र इन्जिनको खराबी पत्ता लगाउँछु। → I repair motorcycles and diagnose engine faults. | Worker | Repair gap; diagnosis gap/verified ESCO; literal clauses; abilities | Mechanic inference allowed | — / — | ESCO relationship review. |
| ne-05 | सवारी चालक अनुमतिपत्र अनिवार्य छ, प्राथमिक उपचार जाने राम्रो। → Driving licence required; first aid preferred. | Employer | First Aid; “प्राथमिक उपचार जाने राम्रो”; preferred; 181 | Driver target inference allowed | — / driving licence required | Licence separated from driving ability. |
| ne-06 | म भित्री भित्ता रङ्गाउँछु र रङ मिसाउँछु। → I paint interior walls and mix colours. | Worker | Wall Painting 34; colour mixing gap; literal clauses; abilities | Painter inference allowed | — / — | Translation review. |
| ne-07 | पानीको पाइप जडान र चुहावट मर्मत गर्ने प्लम्बर चाहिन्छ। → A plumber for pipe fitting and leak repair is needed. | Employer | Pipe Fitting 6; Leak Repair 7; literal clauses; required | Plumber target occupation | — / — | Corrected target/identity distinction. |
| ne-08 | मैले कक्षा दस पास गरेको छु र दुई वर्ष डकर्मी काम गरेको छु। → I passed grade ten and worked as a mason for two years. | Worker | Masonry gap; “डकर्मी काम”; former/current activity ? | Mason explicit/activity ? | 2 years / grade ten | Identity tense and skill implication require review. |
| ne-09 | म सिलाइ मेसिन चलाउँछु र लुगा मिलाउँछु। → I operate a sewing machine and adjust/alter clothes. | Worker | Sewing Handling 324; Clothing Alteration 327; literal clauses; abilities | Tailor inference allowed | — / — | “assembles clothing” explicitly rejected as equivalent. |
| ne-10 | कोठा निसङ्क्रमण गर्न जान्ने सफाइकर्मी चाहियो, लुगा धुने अनुभव भए राम्रो। → Cleaner who can disinfect rooms; laundry experience preferred. | Employer | Room disinfection gap required; laundry ambiguous preferred | Cleaner target occupation | laundry experience preferred / — | Laundry concept scope. |
| rn-01 | Ma bijuli mistri ho ra ghar wiring garchu. → I am an electrician and do house wiring. | Worker | House Wiring; “ghar wiring”; ability; 2 | Electrician explicit identity | — / — | Romanization review. |
| rn-02 | Ma Nepali khana pakaunchu. → I cook Nepali food. | Worker | Nepali Cuisine Cooking; full sentence; ability; 87 | Cook inference allowed | — / — | Ability is not identity. |
| rn-03 | Kath ko furniture banaune sikarmi chahiyo. → Carpenter for wooden furniture wanted. | Employer | Furniture Making; “Kath ko furniture banaune”; required; 41 | Carpenter target occupation | — / — | Corrected target/identity distinction. |
| rn-04 | Motorcycle repair ra engine fault check garchu. → I repair motorcycles and check engine faults. | Worker | Repair and diagnosis gaps; literal clauses; abilities | Mechanic inference allowed | — / — | “check” versus diagnose. |
| rn-05 | Driving licence chaincha, first aid jane ramro. → Driving licence required; first aid preferred. | Employer | First Aid; “first aid jane ramro”; preferred; 181 | Driver target inference allowed | — / driving licence required | Licence removed from driving ability. |
| rn-06 | Bhitra ko wall paint ra colour mix garchu. → I paint interior walls and mix colours. | Worker | Wall Painting 34; colour mixing gap; literal clauses; abilities | Painter inference allowed | — / — | Provider collapsed two skills. |
| rn-07 | Pipe fit ra leak repair garne plumber chahiyo. → Plumber for pipe fitting and leak repair wanted. | Employer | Pipe Fitting 6; Leak Repair 7; literal clauses; required | Plumber target occupation | — / — | Corrected target/identity distinction. |
| rn-08 | Class ten pass ho, dui barsa masonry gareko. → Passed class ten; did masonry for two years. | Worker | Masonry gap; “masonry”; activity | Mason inference allowed | 2 years / grade ten | Qualification translation. |
| rn-09 | Silai machine chalauna ra luga alter garna aaucha. → Can operate sewing machine and alter clothes. | Worker | Sewing Handling 324; Clothing Alteration 327; literal clauses; abilities | Tailor inference allowed | — / — | — |
| rn-10 | Room disinfect garnu parcha, laundry experience bhaye ramro. → Room disinfection required; laundry experience preferred. | Employer | Disinfection gap required; laundry ambiguous preferred | Cleaner target inference allowed | laundry experience preferred / — | Cleaner is not named. |
| mx-01 | म electrician हुँ र house wiring गर्छु। → I am an electrician and do house wiring. | Worker | House Wiring; “house wiring”; ability; 2 | Electrician explicit identity | — / — | — |
| mx-02 | Ma cook ho, नेपाली खाना र momo बनाउँछु। → I am a cook and make Nepali food and momo. | Worker | Nepali Cuisine Cooking 87; momo-making gap; literal clauses; abilities | Cook explicit identity | — / — | Momo taxonomy scope. |
| mx-03 | Furniture बनाउन सक्ने carpenter required. → Carpenter able to make furniture required. | Employer | Furniture Making; “Furniture बनाउन सक्ने”; required; 41 | Carpenter target occupation | — / — | Corrected target/identity distinction. |
| mx-04 | म motorcycle repair र engine diagnosis गर्छु। → I do motorcycle repair and engine diagnosis. | Worker | Repair and diagnosis gaps; literal clauses; abilities | Mechanic inference allowed | — / — | — |
| mx-05 | Driving licence अनिवार्य, first aid preferred. → Driving licence required; first aid preferred. | Employer | First Aid; “first aid preferred”; preferred; 181 | Driver target inference allowed | — / driving licence required | Licence removed from driving ability. |
| mx-06 | Wall paint गर्छु र colour mix पनि। → I paint walls and mix colours. | Worker | Wall Painting 34; colour mixing gap; literal clauses; abilities | Painter inference allowed | — / — | — |
| mx-07 | Pipe fitting र leak repair गर्ने plumber चाहियो। → Plumber for pipe fitting and leak repair wanted. | Employer | Pipe Fitting 6; Leak Repair 7; literal clauses; required | Plumber target occupation | — / — | Corrected target/identity distinction. |
| mx-08 | Class 10 पास, 2 years masonry experience छ। → Passed class 10; two years masonry experience. | Worker | Masonry gap; “masonry”; ability/activity | Mason inference allowed | 2 years / grade ten | — |
| mx-09 | Silai machine operate गर्छु अनि clothes alter गर्छु। → I operate a sewing machine and alter clothes. | Worker | Sewing Handling 324; Clothing Alteration 327; literal clauses; abilities | Sewing-machine operator and clothing-alterer are separate allowed suggestions | — / — | Removed tailor/suggestion synonym conflation. |
| mx-10 | Room disinfect must, laundry experience भए राम्रो। → Room disinfection required; laundry experience preferred. | Employer | Disinfection gap required; laundry ambiguous preferred | Cleaner target inference allowed | laundry experience preferred / — | Cleaner is not named. |
| an-01 | I do not know house wiring. → same | Worker | House Wiring negated; “house wiring”; 2 | — | — / — | Abstention scoped to positive skill/mapping only. |
| an-02 | मलाई गाडी चलाउन आउँदैन। → I cannot drive. | Worker | Generic driving negated; full sentence; ambiguous canonical | — | — / — | Car-driving specificity rejected. |
| an-03 | Ma plumber hoina ra pipe fit garna aaudaina. → I am not a plumber and cannot fit pipes. | Worker | Pipe Fitting negated; “pipe fit garna aaudaina”; 6 | Plumber negated | — / — | Abstention must not suppress negated occupation. |
| an-04 | Painting experience not required; wiring चाहिन्छ। → Painting experience excluded; wiring required. | Employer | Generic painting excluded; generic wiring required; literal clauses; no canonical IDs | — | — / — | Wall/house specificity rejected; abstention only for mapping. |
| an-05 | I worked on plants. → same; “plants” ambiguous | Worker | — | — | past plant work, years unknown / — | Abstain from skill mapping, not experience evidence. |
| an-06 | Ma machine ko kaam garchu. → I do machine work. | Worker | — due ambiguity | Machine-work unsupported as occupation | — / — | Abstain from skills, mappings, occupations. |
| an-07 | A technician is wanted, preferably with service experience. → same | Employer | — | Technician target occupation | service experience preferred, scope uncertain / — | Abstention scoped to skill mapping. |
| an-08 | म helper हो, सबै काम अलिअलि गर्छु। → I am a helper and do a little of everything. | Worker | — due genericity | Helper explicit identity | — / — | Preserve identity while abstaining from skills. |
| an-09 | Cooking is preferred, but the worker must not handle alcohol. → same | Employer | Generic cooking preferred; alcohol handling negated; literal clauses; no canonical IDs | — | — / — | Cook-fish narrower; abstention only for mapping. |
| an-10 | म पहिले सिकर्मी थिएँ तर अहिले काठको काम गर्दिनँ। → I was formerly a carpenter but no longer do woodwork. | Worker | Generic woodworking negated; “काठको काम गर्दिनँ”; no canonical ID | Carpenter former occupation | former carpentry activity, years unknown / — | Do not infer a specific woodworking skill. |

## Independent review flags

- `ne-08`: whether the first-person mason phrase is an explicit occupation or
  only occupational activity.
- `an-04`: whether generic “wiring” should remain fully ambiguous or may map to
  a broader electrical-wiring concept not presently available locally.
- Generic laundry, driving, cooking, painting, woodworking, and colour mixing
  require taxonomy-scope adjudication.
- Full-sentence fallback evidence is literal but intentionally conservative;
  reviewers should narrow it to the minimal supported source span.
