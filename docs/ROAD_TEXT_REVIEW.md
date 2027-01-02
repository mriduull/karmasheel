# Texts and attribution that people must approve

**Only rows marked "wording approved" are approved.** The project owner approved their English and Nepali on 2026-12-27 (ROUTE-1B and 1C). That is
a decision about the words. It is not a check by an independent Nepali reader, by workers on a phone, or by somebody who answers for
law, and neither the flags nor the provider's terms are approved by it. Every other row is **not approved**. All Nepali was first written by a machine. The English was accepted by technical reviews only, not
by somebody who answers for privacy or law. For the other words of the application see [NEPALI_TERMINOLOGY.md](NEPALI_TERMINOLOGY.md).

**How to use it.** A fluent Nepali speaker, best together with one or two workers, reads each row on the page itself, at the width of a
phone. Put a name and a date in the last column, or a better text. The texts here are a copy: the ones in use are in
`backend/config/api_messages.json` (English) and `frontend/src/i18n/locales/{en,ne}/`. Change them there, then here.

| Part | Must be approved before |
|---|---|
| 1 and 2, notices | the flags are switched on for real people |
| 3, confirmation | **any** release: it is used with the flags off too |
| 4 and 5 | the flags are switched on for real people |
| 6, attribution | the flags are switched on in public; the map already uses it |

## 1. Consent for the saved home

People decide by this text. **If its meaning changes, in either language, raise `POLICY_VERSION` before anybody is asked.**
Ask the reader to say in their own words: what is sent, to whom, what the employer sees, and what happens after "no".

| No. | Key | English | Nepali (draft) | Approved by, date |
|---|---|---|---|---|
| 1 | `server.commute_consent_notice` | If you agree, we send approximate locations of your saved home and workplaces to Geoapify, an outside company, to estimate road distances and travel times.<br><br>Before sending your home location, we reduce its precision to about 100 metres. It can still reveal roughly where you live.<br><br>You can withdraw your permission at any time. Your saved location stays in your profile, but information already sent cannot be taken back.<br><br>Employers do not see your home location, distance, travel time or whether you agreed.<br><br>You can still receive job suggestions without agreeing. These suggestions will not include a verified road distance from your home. | तपाईं सहमत हुनुभयो भने कामसम्मको बाटोको दूरी र लाग्ने समयको अनुमान गर्न हामी तपाईंको प्रोफाइलमा सेभ गरेको घर र काम गर्ने ठाउँको अन्दाजी लोकेसन Geoapify भन्ने बाहिरी कम्पनीलाई पठाउँछौँ।<br><br>घरको लोकेसन पठाउनुअघि त्यसलाई करिब 100 मिटरको स्तरमा अन्दाजी बनाउँछौँ। तैपनि तपाईं कता बस्नुहुन्छ भन्ने मोटामोटी थाहा हुन सक्छ।<br><br>जुनसुकै बेला सहमति फिर्ता लिन सक्नुहुन्छ। प्रोफाइलमा सेभ गरेको ठाउँ रहिरहन्छ, तर पठाइसकेको जानकारी फिर्ता लिन सकिँदैन।<br><br>तपाईंको घरको ठाउँ, दूरी, लाग्ने समय वा तपाईंले सहमति दिनुभयो कि दिनुभएन भन्ने कुरा रोजगारदाताले देख्दैनन्।<br><br>सहमति नदिए पनि कामका सुझाव हेर्न सक्नुहुन्छ। तर ती सुझावमा तपाईंको घरबाट बाटोको दूरी पुष्टि गरिएको हुँदैन। | **wording approved** by the project owner, 2026-12-27; not yet released |
| 2 | `server.commute_consent_outdated` | The notice about commute routing has changed. Read the current one and try again. | बाटोको दूरी निकाल्ने जानकारी बदलिएको छ। नयाँ जानकारी पढेर फेरि प्रयास गर्नुहोस्। | **not approved** |
| 3 | `commute.consent.title` | Road distances from your home | तपाईंको घरबाट बाटोको दूरी | **not approved** |
| 4 | `commute.consent.statusOn` | You agreed on {{date}}. | तपाईंले {{date}} मा सहमति दिनुभएको छ। | **not approved** |
| 5 | `commute.consent.statusOff` | You have not agreed. Distances from your home are not worked out. | तपाईंले सहमति दिनुभएको छैन। घरबाट दूरी निकालिँदैन। | **not approved** |
| 6 | `commute.consent.statusWithdrawn` | Your agreement ended on {{date}}. | तपाईंको सहमति {{date}} मा सकियो। | **wording approved** by the project owner, 2026-12-27; not yet released |
| 7 | `commute.consent.statusOutdated` | The notice has changed since you agreed. Read it and decide again. | तपाईंले सहमति दिएपछि यो जानकारी बदलिएको छ। नयाँ जानकारी पढेर सहमति दिने कि नदिने, फेरि निर्णय गर्नुहोस्। | **wording approved** by the project owner, 2026-12-27; not yet released |
| 8 | `commute.consent.agree` | I agree | म सहमत छु | **not approved** |
| 9 | `commute.consent.withdraw` | Withdraw my agreement | सहमति फिर्ता लिनुहोस् | **not approved** |
| 10 | `commute.consent.needsLocation` | To see distances, also save your location above. | दूरी हेर्न माथि आफ्नो ठाउँ पनि सेभ गर्नुहोस्। | **not approved** |
| 11 | `commute.consent.needsMode` | To see distances, also choose how you travel above. | दूरी हेर्न माथि केमा जानुहुन्छ, त्यो पनि छान्नुहोस्। | **not approved** |
| 12 | `commute.consent.other` | This is only about your saved location. Searching from another place asks you each time. | यो प्रोफाइलमा सेभ गरेको ठाउँका लागि मात्र हो। अर्को ठाउँबाट खोज्दा हरेक पटक सोधिन्छ। | **not approved** |

Questions: Is it clear that a company **outside** gets the approximate place? That "about 100 metres" still shows roughly where someone lives? That
withdrawing does not call back what was sent? Does सहमति sound like a free choice?

## 2. Search from another place

Pressing the button is the permission, for that one search. So the notice must be understood before.

| No. | Key | English | Nepali (draft) | Approved by, date |
|---|---|---|---|---|
| 13 | `server.road_browse_notice` | When you press Search, we may send an approximate starting location to Geoapify, an outside company, to find jobs by road distance.<br><br>We reduce the location's precision to about 1 kilometre. It can still reveal roughly where you are.<br><br>Your permission is for this search only. We do not save the starting location as a raw coordinate or change your profile. You can also browse jobs without sharing a starting location. | खोज्नुहोस् थिच्दा बाटोको दूरी हेरेर काम खोज्न हामी तपाईंले छानेको सुरु गर्ने ठाउँको अन्दाजी लोकेसन Geoapify भन्ने बाहिरी कम्पनीलाई पठाउन सक्छौँ।<br><br>पठाउनुअघि लोकेसनलाई करिब 1 किलोमिटरको स्तरमा अन्दाजी बनाउँछौँ। तैपनि तपाईं कता हुनुहुन्छ भन्ने मोटामोटी थाहा हुन सक्छ।<br><br>यो अनुमति यही खोजीका लागि मात्र हो। तपाईंले छानेको ठाउँको ठ्याक्कै लोकेसन हामी सेभ गर्दैनौँ, र तपाईंको प्रोफाइल पनि बदलिँदैन। सुरु गर्ने ठाउँ नराखी पनि काम हेर्न सक्नुहुन्छ। | **wording approved** by the project owner, 2026-12-27; not yet released |
| 14 | `server.road_browse_off` | Searching by road distance is not available now. | अहिले बाटोको दूरी हेरेर काम खोज्न मिल्दैन। | **not approved** |
| 15 | `commute.browse.place` | Another place | अर्को ठाउँ | **not approved** |
| 16 | `commute.browse.placeHint` | Used only for this search. Your profile does not change. | यही खोजीका लागि मात्र हो। तपाईंको प्रोफाइल बदलिँदैन। | **not approved** |
| 17 | `commute.browse.useCurrent` | Use where I am now | म अहिले भएको ठाउँ | **not approved** |
| 18 | `commute.browse.chooseOnMap` | Choose on the map | नक्सामा छान्नुहोस् | **not approved** |
| 19 | `commute.browse.currentChosen` | Where you are now is chosen. | तपाईं अहिले भएको ठाउँ छानियो। | **not approved** |
| 20 | `commute.browse.mapChosen` | A place on the map is chosen. | नक्साको ठाउँ छानियो। | **not approved** |
| 21 | `commute.browse.noPlace` | No place chosen yet. | अहिलेसम्म ठाउँ छानिएको छैन। | **not approved** |
| 22 | `commute.browse.mapNote` | The map and place search use outside services. Opening or moving the map shares information about the area you are viewing. Searching for a place shares what you type. The road-distance search starts only when you press Search. | नक्सा हेर्न र ठाउँ खोज्न बाहिरी सेवा प्रयोग हुन्छ। नक्सा खोल्दा वा सार्दा तपाईंले हेरिरहेको क्षेत्रको जानकारी जान्छ। ठाउँ खोज्दा तपाईंले टाइप गरेको कुरा पनि जान्छ। बाटोको दूरी हेर्ने खोजी भने खोज्नुहोस् थिचेपछि मात्र सुरु हुन्छ। | **wording approved** by the project owner, 2026-12-27; not yet released |
| 23 | `commute.browse.mapLabel` | Place to start from | यात्रा सुरु गर्ने ठाउँ | **wording approved** by the project owner, 2026-12-27; not yet released |
| 24 | `commute.browse.submit` | Search | खोज्नुहोस् | **not approved** |

Questions: Is it clear that the place is sent only after the button is pressed, and is not saved?

**Probably wrong:** `commute.browse.mapLabel`. The English is the place to start **from**; जाने ठाउँ can be read as the place to go **to**.

## 3. Confirming the commute

The employer sees this about a person. It must be a free statement, not a promise or a duty.

| No. | Key | English | Nepali (draft) | Approved by, date |
|---|---|---|---|---|
| 25 | `server.commute_confirmation_notice` | If you can travel to this workplace, you can tell the employer. It is your choice and is not required to apply. Confirming does not guarantee a job. The employer sees whether you confirmed for this job. They do not see where you live, your distance or how you travel. Your confirmation ends if the workplace or employer changes, and you can withdraw it at any time. This is separate from permission to send locations to Geoapify. | यो काम गर्ने ठाउँसम्म आउजाउ गर्न सक्नुहुन्छ भने रोजगारदातालाई भन्न सक्नुहुन्छ। भन्ने कि नभन्ने तपाईंको इच्छा हो। आवेदन दिन यो पक्का गर्नुपर्दैन, र पक्का गर्दैमा काम पाइने निश्चित हुँदैन। तपाईंले यो कामका लागि पक्का गर्नुभयो कि भएन भन्ने मात्रै रोजगारदाताले देख्छन्। तपाईं कहाँ बस्नुहुन्छ, कति टाढा छ वा केमा जानुहुन्छ भन्ने देख्दैनन्। काम गर्ने ठाउँ वा रोजगारदाता बदलियो भने यो पक्का गरेको कुरा लागू हुँदैन। जुनसुकै बेला फिर्ता लिन सक्नुहुन्छ। यो Geoapify लाई ठाउँ पठाउने सहमतिभन्दा छुट्टै हो। | **wording approved** by the project owner, 2026-12-27; not yet released |
| 26 | `server.commute_confirm_action` | I can travel to this workplace | म यो ठाउँमा आउजाउ गर्न सक्छु | **not approved** |
| 27 | `server.commute_withdraw_action` | Withdraw my confirmation | पक्का गरेको कुरा फिर्ता लिनुहोस् | **not approved** |
| 28 | `server.commute_confirmation_active` | You have confirmed that you can travel to this workplace. The employer can see this. | यो ठाउँमा आउजाउ गर्न सक्छु भनेर तपाईंले पक्का गर्नुभएको छ। रोजगारदाताले यो देख्न सक्छन्। | **not approved** |
| 29 | `server.commute_confirmation_none` | You have not confirmed that you can travel to this workplace. | यो ठाउँमा आउजाउ गर्न सक्छु भनेर तपाईंले पक्का गर्नुभएको छैन। | **not approved** |
| 30 | `server.commute_confirmation_workplace_changed` | The workplace or the employer of this job has changed, so your confirmation has ended. Look at the job again and confirm again if you can travel there. | यो कामको ठाउँ वा रोजगारदाता बदलिएको छ, त्यसैले तपाईंले पहिले पक्का गरेको कुरा हट्यो। कामको नयाँ जानकारी हेर्नुहोस्, र त्यहाँ आउजाउ गर्न सक्नुहुन्छ भने फेरि पक्का गर्नुहोस्। | **not approved** |
| 31 | `server.commute_confirmation_place_changed` | The workplace or the employer has just changed. Look at the job again before you confirm. | काम गर्ने ठाउँ वा रोजगारदाता भर्खरै बदलियो। पक्का गर्नुअघि कामको नयाँ जानकारी हेर्नुहोस्। | **not approved** |
| 32 | `server.commute_confirmation_job_closed` | You can't confirm your travel for this job now. | अहिले यो कामका लागि आउजाउ पक्का गर्न मिल्दैन। | **not approved** |
| 33 | `server.commute_confirmed` | The worker has confirmed that they can travel to this workplace. | यो ठाउँमा आउजाउ गर्न सक्छु भनेर कामदारले पक्का गर्नुभएको छ। | **not approved** |
| 34 | `server.commute_not_confirmed` | Travel to this workplace is not confirmed. This does not mean the worker is unable to travel there. | यो काम गर्ने ठाउँमा आउजाउ गर्न सक्ने कुरा पक्का भएको छैन। यसको अर्थ कामदार त्यहाँ आउन सक्नुहुन्न भन्ने होइन। | **wording approved** by the project owner, 2026-12-27; not yet released |
| 35 | `commute.confirmation.title` | Travel to this workplace | यो ठाउँमा आउजाउ | **not approved** |
| 36 | `commute.confirmation.workplace` | Workplace | काम गर्ने ठाउँ | **not approved** |
| 37 | `commute.confirmation.listTitle` | Your travel confirmations | तपाईंले आउजाउ गर्न सक्छु भनेका काम | **not approved** |
| 38 | `commute.confirmation.listHint` | Employers see these for the job named here only. You can withdraw them at any time. | यहाँ लेखिएको कामका रोजगारदाताले मात्र यो देख्छन्। जुनसुकै बेला फिर्ता लिन सकिन्छ। | **not approved** |
| 39 | `commute.confirmation.confirmedAt` | Confirmed on {{date}} | {{date}} मा पक्का गर्नुभएको | **not approved** |
| 40 | `commute.confirmation.unavailable` | The current workplace could not be loaded. You can confirm your travel after it has loaded. | काम गर्ने ठाउँको अहिलेको विवरण देखाउन सकिएन। विवरण देखिएपछि मात्र आउजाउ गर्न सक्छु भनेर पक्का गर्न मिल्छ। | **not approved** |
| 41 | `commute.confirmation.checkAgain` | Look at the workplace again | काम गर्ने ठाउँ फेरि हेर्नुहोस् | **not approved** |

Questions: Could a worker think that confirming is needed to get the job? Could an employer read "not confirmed" as "cannot come"?

## 4. Road distance and estimated time

| No. | Key | English | Nepali (draft) | Approved by, date |
|---|---|---|---|---|
| 42 | `commute.mode.walk` | On foot | हिँडेर | **not approved** |
| 43 | `commute.mode.bicycle` | By bicycle | साइकलमा | **not approved** |
| 44 | `commute.mode.motorcycle` | By motorcycle or scooter | मोटरसाइकल वा स्कुटरमा | **not approved** |
| 45 | `commute.mode.drive` | By car | कारमा | **not approved** |
| 46 | `commute.mode.transit` | By bus or other public transport | बस वा अरू सार्वजनिक सवारीमा | **not approved** |
| 47 | `commute.byRoad` | {{distance}} km by road | बाटो हुँदै {{distance}} किमि | **not approved** |
| 48 | `commute.duration_one` | about {{count}} minute without traffic | जाम नहुँदा करिब {{count}} मिनेट | **not approved** |
| 49 | `commute.duration_other` | about {{count}} minutes without traffic | जाम नहुँदा करिब {{count}} मिनेट | **not approved** |
| 50 | `commute.underMinute` | under a minute without traffic | जाम नहुँदा एक मिनेटभन्दा कम | **not approved** |
| 51 | `commute.estimate` | Times are estimates. The real time can be longer. | समय अन्दाजी हो। साँच्चै जाँदा धेरै लाग्न सक्छ। | **not approved** |
| 52 | `commute.reduced` | The distance is less exact, because the place is not close to a road on the map. | यो ठाउँ नक्सामा भएको बाटोसँगै छैन, त्यसैले दूरी अलि फरक हुन सक्छ। | **not approved** |
| 53 | `commute.borderline` | This is close to the longest distance you chose. | यो तपाईंले छानेको दूरीको छेउछाउमै पर्छ। | **not approved** |
| 54 | `commute.outside` | This is farther than the distance you chose. | यो तपाईंले छानेको दूरीभन्दा टाढा छ। | **not approved** |
| 55 | `commute.settings.title` | How you travel | काममा केमा जानुहुन्छ | **not approved** |
| 56 | `commute.settings.hint` | Used to work out road distances to jobs. You can leave it empty. | कामसम्मको बाटोको दूरी निकाल्न प्रयोग हुन्छ। नछाने पनि हुन्छ। | **not approved** |
| 57 | `commute.settings.label` | How do you usually go to work? | प्रायः काममा केमा जानुहुन्छ? | **not approved** |
| 58 | `commute.settings.none` | Not chosen | छानिएको छैन | **not approved** |
| 59 | `commute.browse.from` | Where do you start from? | कहाँबाट जानुहुन्छ? | **not approved** |
| 60 | `commute.browse.home` | My saved location | प्रोफाइलमा सेभ गरेको ठाउँ | **not approved** |
| 61 | `commute.browse.homeHint` | Uses the location and the way of travelling in your profile. &lt;page>Open your profile&lt;/page> | प्रोफाइलमा राखेको ठाउँ र जाने तरिका प्रयोग हुन्छ। &lt;page>आफ्नो प्रोफाइल खोल्नुहोस्&lt;/page> | **not approved** |
| 62 | `commute.browse.homeMode` | You travel: {{mode}} | तपाईं जाने तरिका: {{mode}} | **not approved** |
| 63 | `commute.browse.mode` | How will you travel? | केमा जानुहुन्छ? | **not approved** |
| 64 | `commute.browse.distance` | Longest road distance | बाटो हुँदै बढीमा कति टाढा | **not approved** |
| 65 | `commute.browse.incomplete` | First choose a place, how you travel and a distance. | पहिले ठाउँ, केमा जाने र कति टाढासम्म भन्ने छान्नुहोस्। | **not approved** |
| 66 | `commute.browse.incompleteHome` | First choose a distance. | पहिले कति टाढासम्म भन्ने छान्नुहोस्। | **not approved** |
| 67 | `commute.browse.title` | Search by road distance | बाटोको दूरी हेरेर खोज्नुहोस् | **not approved** |
| 68 | `commute.browse.resultsHome` | Jobs by road from your saved location | प्रोफाइलमा सेभ गरेको ठाउँबाट बाटोको दूरी हेरेर भेटिएका काम | **not approved** |
| 69 | `commute.browse.resultsPlace` | Jobs by road from the place you chose | तपाईंले छानेको ठाउँबाट बाटोको दूरी हेरेर भेटिएका काम | **not approved** |
| 70 | `commute.browse.resultsWithin` | Within {{km}} km by road · {{mode}} | बाटो हुँदै {{km}} किमिभित्र · {{mode}} | **not approved** |
| 71 | `commute.browse.resultsWithinHome` | Within {{km}} km by road | बाटो हुँदै {{km}} किमिभित्र | **not approved** |
| 72 | `commute.score.withoutDistance` | out of 100, distance not counted | 100 मा, दूरी नजोडी | **not approved** |
| 73 | `commute.score.withoutTravel` | out of 100, travel not counted | 100 मा, आउजाउ नजोडी | **not approved** |
| 74 | `commute.score.range` | With the distance, the score would be between {{low}} and {{high}}. | दूरी जोड्दा यो अङ्क {{low}} देखि {{high}} सम्म हुन सक्छ। | **not approved** |
| 75 | `commute.score.wage` | Wage fit | ज्याला कति मिल्छ | **not approved** |
| 76 | `commute.mutualFitHint` | How well this suits both sides. Travel is not counted. | कामदार र रोजगारदाता दुवैलाई कति मिल्छ भन्ने हो। यसमा आउजाउ जोडिएको छैन। | **not approved** |
| 77 | `landing.matchline.distance` | Only {{distance}} km by road from Suman’s saved location in Patan. | सुमनले पाटनमा राखेको ठाउँबाट बाटो हुँदै {{distance}} किमि मात्र टाढा। | **not approved** |

Questions: Is it clear that the distance follows the road? Does "without traffic" sound like a promise of a time? Is जाम the right word outside cities?

## 5. Unknown, unavailable and incomplete

Unknown must never read as "0 km", "too far" or "no job". Incomplete must not read as "these are the best".

| No. | Key | English | Nepali (draft) | Approved by, date |
|---|---|---|---|---|
| 78 | `commute.unknown` | Road distance not known | बाटोको दूरी थाहा छैन | **not approved** |
| 79 | `commute.unknownReason` | The road distance is not known. | बाटोको दूरी थाहा भएन। | **not approved** |
| 80 | `commute.working` | Working out road distances. This can take several seconds. | बाटोको दूरी निकालिँदै छ। केही सेकेन्ड लाग्न सक्छ। | **not approved** |
| 81 | `commute.group.verified` | Road distance known | बाटोको दूरी थाहा भएका काम | **not approved** |
| 82 | `commute.group.notVerified` | Jobs with unknown road distance | बाटोको दूरी थाहा नभएका काम | **wording approved** by the project owner, 2026-12-27; not yet released |
| 83 | `commute.group.notVerifiedHint` | These jobs may suit you too. They are kept apart because the distance is not known. | यी काम पनि तपाईंलाई मिल्न सक्छन्। दूरी थाहा नभएकाले मात्र छुट्टै राखिएको हो। | **not approved** |
| 84 | `commute.coverage.notChecked` | Jobs whose distance was not checked: {{count}} | दूरी नहेरिएका काम: {{count}} | **not approved** |
| 85 | `commute.coverage.outside` | Jobs farther than the distance you chose: {{count}} | तपाईंले छानेको दूरीभन्दा टाढाका काम: {{count}} | **not approved** |
| 86 | `commute.coverage.retry_one` | You can search by distance again in about {{count}} minute. | करिब {{count}} मिनेटपछि फेरि दूरी हेरेर खोज्न सकिन्छ। | **not approved** |
| 87 | `commute.coverage.retry_other` | You can search by distance again in about {{count}} minutes. | करिब {{count}} मिनेटपछि फेरि दूरी हेरेर खोज्न सकिन्छ। | **not approved** |
| 88 | `commute.browse.failed` | Road distances could not be worked out. | बाटोको दूरी निकाल्न सकिएन। | **not approved** |
| 89 | `commute.browse.fallback` | The jobs below are not filtered by distance. | तलका काम दूरी हेरेर छानिएका होइनन्। | **not approved** |
| 90 | `commute.browse.noneInRange` | No jobs within this road distance | यति दूरीभित्र काम भेटिएन | **not approved** |
| 91 | `commute.browse.noneInRangeHint` | Choose a longer distance, or look at all jobs. | अझ टाढासम्म खोज्नुहोस्, वा सबै काम हेर्नुहोस्। | **not approved** |
| 92 | `commute.browse.showAll` | Show all jobs | सबै काम हेर्नुहोस् | **not approved** |
| 93 | `commute.browse.allJobs` | All jobs | सबै काम | **not approved** |
| 94 | `commute.browse.allJobsHint` | Not filtered by distance. | दूरी हेरेर छानिएको होइन। | **not approved** |
| 95 | `server.commute_state_verified` | The distance by road is known. | बाटोको दूरी थाहा छ। | **not approved** |
| 96 | `server.commute_state_no_route` | The map has no route for this way of travelling. There may still be one. | यसरी जाने बाटो नक्सामा भेटिएन। तर बाटो हुन पनि सक्छ। | **not approved** |
| 97 | `server.commute_state_imprecise` | The place is too far from a road on the map, so the distance is not known. | यो ठाउँ नक्सामा भएको बाटोबाट टाढा छ, त्यसैले दूरी थाहा भएन। | **not approved** |
| 98 | `server.commute_state_snap_unknown` | It is not clear which road leads to this place, so the distance is not known. | यो ठाउँमा कुन बाटोबाट पुगिन्छ भन्ने स्पष्ट छैन, त्यसैले दूरी थाहा भएन। | **not approved** |
| 99 | `server.commute_state_too_far` | This place is too far away to work out the distance by road. | यो ठाउँ धेरै टाढा छ, त्यसैले बाटोको दूरी निकाल्न मिल्दैन। | **not approved** |
| 100 | `server.commute_state_no_consent` | You have not allowed Geoapify to work out distances. You can allow it in your profile. | दूरी निकाल्न Geoapify लाई ठाउँ पठाउने सहमति तपाईंले दिनुभएको छैन। चाहनुहुन्छ भने प्रोफाइलमा गएर सहमति दिन सक्नुहुन्छ। | **not approved** |
| 101 | `server.commute_state_no_location` | Add your location to your profile to see distances. | दूरी हेर्न प्रोफाइलमा आफ्नो ठाउँ राख्नुहोस्। | **not approved** |
| 102 | `server.commute_state_mode_unspecified` | Choose how you travel to see distances. | दूरी हेर्न तपाईं केमा जानुहुन्छ, छान्नुहोस्। | **not approved** |
| 103 | `server.commute_state_mode_unsupported` | Distances cannot be worked out for public transport. | बस, माइक्रोजस्ता सार्वजनिक सवारीको दूरी निकाल्न मिल्दैन। | **not approved** |
| 104 | `server.commute_state_budget_exhausted` | The limit for working out road distances has been reached. Try again later, or browse jobs without distances. | बाटोको दूरी निकाल्ने सीमा पुगेको छ। पछि फेरि प्रयास गर्नुहोस्, वा दूरी नहेरी काम हेर्नुहोस्। | **wording approved** by the project owner, 2026-12-27; not yet released |
| 105 | `server.commute_state_temporarily_unavailable` | The distance could not be worked out just now. Try again later. | अहिले दूरी निकाल्न सकिएन। केही बेरपछि फेरि प्रयास गर्नुहोस्। | **not approved** |
| 106 | `server.commute_state_not_checked` | The distance has not been worked out yet. | दूरी अझै निकालिएको छैन। | **not approved** |
| 107 | `server.commute_state_not_calculated` | The distance is not worked out for jobs you have applied to, or while you are not available for work. | तपाईंले आवेदन दिइसकेको काम, वा तपाईं अहिले काम गर्न नसक्ने अवस्थामा हुँदा दूरी निकालिँदैन। | **not approved** |
| 108 | `server.commute_state_visitor_limit` | Too many searches by distance. Wait a little, or look at jobs without distances. | दूरी हेरेर धेरै पटक खोजियो। केही बेर पर्खनुहोस्, वा दूरी नहेरी काम हेर्नुहोस्। | **not approved** |
| 109 | `server.commute_ranking_complete` | All jobs whose distance could make a difference were checked. | दूरीले फरक पार्न सक्ने सबै काम हेरियो। | **not approved** |
| 110 | `server.commute_ranking_limited` | Only some jobs were checked. There may be others that suit you better. | केही काम मात्र हेरियो। अझ मिल्ने अरू काम पनि हुन सक्छन्। | **not approved** |
| 111 | `server.commute_ranking_interrupted` | Not all distances could be worked out. There may be others that suit you better. | सबै दूरी निकाल्न सकिएन। अझ मिल्ने अरू काम पनि हुन सक्छन्। | **not approved** |
| 112 | `server.commute_ranking_without_commute` | These jobs are shown without distances. | यी काम दूरी नहेरी देखाइएका हुन्। | **not approved** |

## Other texts approved with them

They were not on this page before. S numbers are those of the approval package of 2026-12-27. The last one stands once under the title of Recommended Jobs, Opportunity
Advisory and Recommended Workers.

| No. | Key | English | Nepali | Approved by, date |
|---|---|---|---|---|
| S1 | `profile.worker.locationHint` | Optional. We use your saved location for road distances only if you agree separately. We never guess it from your address. | ठाउँ राख्नैपर्छ भन्ने छैन। छुट्टै सहमति दिनुभयो भने मात्रै सेभ गरेको ठाउँ बाटोको दूरी निकाल्न प्रयोग हुन्छ। हामी ठेगानाबाट ठाउँ अनुमान गर्दैनौँ। | **wording approved** by the project owner, 2026-12-27; not yet released |
| S2 | `profile.worker.locationLabel` | Your usual starting location for work | काममा जान प्रायः निस्कने ठाउँ | **wording approved** by the project owner, 2026-12-27; not yet released |
| S38 | `location.noAddress` | The address could not be found, but your selected location is still available. | यो ठाउँको ठेगाना भेटिएन, तर छानेको ठाउँ यथावत् छ। | **wording approved** by the project owner, 2026-12-27; not yet released |
| S49 | `recommendations.jobs.emptyTitle` | No job suggestions right now | अहिले कामका सुझाव छैनन्। | **wording approved** by the project owner, 2026-12-27; not yet released |
| S53 | `recommendations.jobs.noProfileBody` | Add your skills to get better job suggestions. Add a location and give permission separately if you want road distances. | कामका राम्रा सुझाव पाउन आफ्नो सीप राख्नुहोस्। बाटोको दूरी पनि हेर्न चाहनुहुन्छ भने ठाउँ राखेर छुट्टै सहमति दिनुहोस्। | **wording approved** by the project owner, 2026-12-27; not yet released |
| S85 | `recommendations.opportunities.intro` | These are jobs that came close in our match estimate. See which skills could improve your match. Recommended Jobs shows your stronger matches. The employer makes the final hiring decision. | यहाँ तपाईंलाई मिल्न थोरै मात्र नपुगेका काम र अझ मिल्न मद्दत गर्ने सीपका सुझाव छन्। अहिले नै राम्ररी मिल्ने काम “तपाईंलाई मिल्ने कामहरू” मा हेर्न सक्नुहुन्छ। काममा लिने अन्तिम निर्णय रोजगारदाताले गर्नुहुन्छ। | **wording approved** by the project owner, 2026-12-27; not yet released |
| S86 | `recommendations.opportunities.emptyTitle` | No near-miss jobs to show right now | अहिले मिल्न थोरै मात्र नपुगेका काम देखिएका छैनन् | **wording approved** by the project owner, 2026-12-27; not yet released |
| S91 | `recommendations.opportunities.skillsIntro` | Learning these skills could improve your match for more of the jobs above. | यी सीप सिक्दा माथिका अझ धेरै काम तपाईंसँग मिल्न सक्छन्। | **wording approved** by the project owner, 2026-12-27; not yet released |
| S93 | `recommendations.opportunities.neededFor_one` | &lt;skill/> — a required skill for {{count}} job that came close in our match estimate. | &lt;skill/> — हाम्रो अनुमानमा तपाईंलाई मिल्न नजिक रहेको {{count}} वटा कामका लागि चाहिने सीप। | **wording approved** by the project owner, 2026-12-27; not yet released |
| S94 | `recommendations.opportunities.neededFor_other` | &lt;skill/> — a required skill for {{count}} jobs that came close in our match estimate. | &lt;skill/> — हाम्रो अनुमानमा तपाईंलाई मिल्न नजिक रहेका {{count}} वटा कामका लागि चाहिने सीप। | **wording approved** by the project owner, 2026-12-27; not yet released |
| new | `match.estimateNote` | Match scores are estimates based on the available information. They do not guarantee eligibility, selection or employment. | उपलब्ध जानकारीका आधारमा काम कति मिल्छ भन्ने अनुमान गरिएको हो। यो अङ्कले कामका लागि योग्य ठहरिने, छनोट हुने वा काम पाइने निश्चित गर्दैन। | **wording approved** by the project owner, 2026-12-27; not yet released |

## Maps in forms, and the check of the saved place

Approved with ROUTE-1C. L4 is the label of the box to tick. L5 is shown when another place has been saved.

| No. | Key | English | Nepali | Approved by, date |
|---|---|---|---|---|
| L1 | `location.privacyNotice` | The map and place search use outside services. Opening or moving the map shares information about the area you are viewing. Searching for a place shares what you type. | नक्सा हेर्न र ठाउँ खोज्न बाहिरी सेवा प्रयोग हुन्छ। नक्सा खोल्दा वा सार्दा तपाईंले हेरिरहेको क्षेत्रको जानकारी जान्छ। ठाउँ खोज्दा तपाईंले टाइप गरेको कुरा पनि जान्छ। | **wording approved** by the project owner, 2026-12-27; not yet released |
| L2 | `location.open` | Open map and place search | नक्सा खोल्नुहोस् र ठाउँ खोज्नुहोस् | **wording approved** by the project owner, 2026-12-27; not yet released |
| L3 | `commute.consent.reviewNotice` | Before agreeing, check that your saved location is the place you usually start from when travelling to work. Update it if needed. | सहमति दिनुअघि प्रोफाइलमा सेभ गरेको ठाउँ तपाईं काममा जान प्रायः निस्कने ठाउँ नै हो कि होइन, हेर्नुहोस्। आवश्यक परे ठाउँ सच्याउनुहोस्। | **wording approved** by the project owner, 2026-12-27; not yet released |
| L4 | `commute.consent.reviewed` | I have checked my saved location. | मैले सेभ गरेको ठाउँ जाँच गरेको छु। | **wording approved** by the project owner, 2026-12-27; not yet released |
| L5 | `server.commute_consent_location_changed` | Your saved location has changed. Check it again before you agree. | तपाईंले सेभ गरेको ठाउँ फेरिएको छ। सहमति दिनुअघि फेरि जाँच गर्नुहोस्। | **wording approved** by the project owner, 2026-12-27; not yet released |

The two differences found with ROUTE-1B are corrected:

1. **Maps in the worker profile, the employer profile and the job form** are loaded only by the button L2, below the notice L1.
2. **Places saved under the old Nepali label** ("काम गर्न चाहेको ठाउँ", where one *wants to work*) are not changed. Workers have to check the saved
   place (L3, L4) before they can agree.

The project owner also decided on 2026-12-27 that **every change of the saved place needs a new check and a new agreement**.

Row 6 is shown after every ended agreement, whether it was withdrawn or ended by another saved place. The record has only the date, not the
reason, so the approved words name none.

## 6. Attribution

| No. | Where | Shown now | To confirm | Approved by, date |
|---|---|---|---|---|
| A1 | Road distances | Road distances: &lt;geoapify>Powered by Geoapify&lt;/geoapify> \| &lt;osm>© OpenStreetMap contributors&lt;/osm> / बाटोको दूरी: &lt;geoapify>Powered by Geoapify&lt;/geoapify> \| &lt;osm>© OpenStreetMap contributors&lt;/osm> | Is it enough, also for lists where it stands once? | **not approved** |
| A2 | Map with Geoapify tiles | © OpenStreetMap contributors \| © Geoapify | The free plan seems to ask for the words **"Powered by Geoapify"**, which are not here | **not approved, probably to be changed** |
| A3 | Map with the replacement tiles | © OpenStreetMap contributors | OpenStreetMap's rules for using its tiles, before public use | **not approved** |
| A4 | Address search | nothing besides the map | Does the search need its own? | **not approved** |

- Geoapify's pages for [maps](https://www.geoapify.com/static-maps-api/) and its [free plan](https://www.geoapify.com/is-google-maps-api-free/) ask for its
  own name with a link and for OpenStreetMap. No rule only for routing was found. These are descriptions, not the contract: a person
  must read the current terms, also about storing distances for 7 days and about personal data.
- Whether the words stay English in the Nepali interface is a decision too. Now they do.

## Not part of this approval

The 779 draft Nepali aliases and the expanded candidate index stay switched off. Approving texts here does not activate them.
