import type { Translation } from '../../types'
import type * as en from '../en/server'

export const server: Translation<typeof en.server> = {
  field_required: 'यो नभरी हुँदैन।',
  field_null: 'यो खाली छोड्न मिल्दैन।',
  field_blank: 'यो खाली छोड्न मिल्दैन।',
  text_too_long: 'यहाँ बढीमा {{max_length}} अक्षर लेख्न मिल्छ।',
  list_too_long: 'एक पटकमा बढीमा {{max_length}} वटा राख्न मिल्छ।',
  number_invalid: 'यहाँ अङ्क मात्र लेख्नुहोस्।',
  integer_invalid: 'यहाँ पूरा अङ्क लेख्नुहोस्, जस्तै 5।',
  number_too_small: 'यो {{min_value}} वा त्योभन्दा बढी हुनुपर्छ।',
  number_too_large: 'यो {{max_value}} वा त्योभन्दा कम हुनुपर्छ।',
  too_many_digits: 'जम्मा {{max_digits}} अङ्कभन्दा लामो लेख्न मिल्दैन।',
  too_many_decimal_places: 'दशमलवपछि बढीमा {{max_decimal_places}} अङ्क लेख्न मिल्छ।',
  too_many_whole_digits: 'दशमलवअघि बढीमा {{max_whole_digits}} अङ्क लेख्न मिल्छ।',
  choice_invalid: '“{{value}}” छान्न मिल्दैन। सूचीबाट अर्को छान्नुहोस्।',
  reference_not_found: 'छानेको कुरा ({{value}}) अब भेटिएन। अर्को छान्नुहोस्।',
  email_invalid: 'इमेल मिलेन। सही इमेल लेख्नुहोस्।',
  file_empty: 'यो फाइल खाली छ। अर्को फाइल छान्नुहोस्।',
  file_name_too_long: 'फाइलको नाम धेरै लामो छ: बढीमा {{max_length}} अक्षर हुन मिल्छ, यसमा {{length}} छ।',
  file_type_not_allowed: '“{{extension}}” फाइल राख्न मिल्दैन। यस्ता फाइल मात्र मिल्छ: {{allowed_extensions}}।',
  not_authenticated: 'यसका लागि पहिले लग इन गर्नुहोस्।',
  authentication_failed: 'लग इन मिलेन। फेरि प्रयास गर्नुहोस्।',
  permission_denied: 'तपाईंको खाताबाट यो गर्न मिल्दैन।',
  not_found: 'भेटिएन।',
  throttled: 'छोटो समयमा धेरै पटक प्रयास भयो। केही बेर पर्खेर फेरि गर्नुहोस्।',
  throttled_wait_one: 'छोटो समयमा धेरै पटक प्रयास भयो। {{count}} सेकेन्डपछि फेरि गर्नुहोस्।',
  throttled_wait_other: 'छोटो समयमा धेरै पटक प्रयास भयो। {{count}} सेकेन्डपछि फेरि गर्नुहोस्।',
  login_failed: 'यो विवरणबाट चलिरहेको खाता भेटिएन। लेखेको कुरा फेरि हेर्नुहोस्।',
  account_not_active: 'यो खाता अहिले चल्दैन। फेरि लग इन गर्नुहोस्।',
  account_not_found: 'यो खाता भेटिएन।',
  account_inactive: 'यो खाता अहिले बन्द छ।',
  session_not_valid: 'तपाईंको लग इनको समय सकियो। फेरि लग इन गर्नुहोस्।',
  token_invalid: 'तपाईंको लग इन अब चल्दैन। फेरि लग इन गर्नुहोस्।',
  token_expired: 'तपाईंको लग इनको समय सकियो। फेरि लग इन गर्नुहोस्।',
  token_revoked: 'तपाईं यसबाट पहिले नै लग आउट भइसक्नुभयो। फेरि लग इन गर्नुहोस्।',
  logout_token_invalid: 'यो लग इनको समय सकियो वा तपाईं पहिले नै लग आउट भइसक्नुभयो।',
  logout_token_not_yours: 'यो लग इन तपाईंको खाताको होइन।',
  workers_only: 'यो काम कामदारको खाताबाट मात्र गर्न मिल्छ।',
  employers_only: 'यो काम रोजगारदाताको खाताबाट मात्र गर्न मिल्छ।',
  verified_employers_only: 'प्रमाणित रोजगारदाताले मात्र यो गर्न मिल्छ।',
  phone_digits: 'फोन नम्बर ठ्याक्कै 10 अङ्कको हुनुपर्छ।',
  phone_taken: 'यो फोन नम्बरबाट पहिले नै खाता खोलिएको छ।',
  name_characters: "नाममा अक्षर, खाली ठाउँ र - ' . चिन्ह मात्र राख्न मिल्छ।",
  name_too_long: 'नाममा बढीमा {{max_length}} अक्षर लेख्न मिल्छ।',
  password_too_short: 'यो पासवर्ड धेरै छोटो छ। यसमा कम्तीमा {{min_length}} अक्षर हुनुपर्छ।',
  password_too_common: 'यो पासवर्ड धेरैले राख्ने खालको छ, अर्को राख्नुहोस्।',
  password_entirely_numeric: 'पासवर्डमा अङ्क मात्र छ, अक्षर पनि राख्नुहोस्।',
  worker_profile_not_found: 'कामदारको प्रोफाइल भेटिएन।',
  worker_profile_required: 'कामदारको प्रोफाइल भेटिएन। पहिले आफ्नो प्रोफाइल बनाउनुहोस्।',
  worker_profile_not_created: 'कामदारको प्रोफाइल बनेको छैन। पहिले प्रोफाइल बनाउनुहोस्।',
  worker_profile_exists: 'कामदारको प्रोफाइल पहिले नै बनिसकेको छ।',
  worker_profile_has_history: 'काममा आवेदन दिइसकेको हुनाले यो प्रोफाइल हटाउन मिल्दैन।',
  employer_profile_not_found: 'रोजगारदाताको प्रोफाइल भेटिएन।',
  employer_profile_not_created: 'रोजगारदाताको प्रोफाइल बनेको छैन। पहिले प्रोफाइल बनाउनुहोस्।',
  employer_profile_exists: 'रोजगारदाताको प्रोफाइल पहिले नै बनिसकेको छ।',
  employer_profile_has_history: 'काम राखिसकेको हुनाले यो प्रोफाइल हटाउन मिल्दैन।',
  pan_vat_digits: 'PAN/VAT नम्बर ठ्याक्कै 9 अङ्कको हुनुपर्छ।',
  pan_vat_taken: 'यो PAN/VAT नम्बर पहिले नै अर्को खातामा राखिएको छ।',
  pan_vat_exists: 'यो PAN/VAT नम्बर पहिले नै अर्को खातामा राखिएको छ।',
  coordinates_incomplete: 'ठाउँ पूरा भएन। नक्साबाट ठाउँ फेरि छान्नुहोस्।',
  commute_consent_outdated:
    'बाटोको दूरी निकाल्ने जानकारी बदलिएको छ। नयाँ जानकारी पढेर फेरि प्रयास गर्नुहोस्।',
  commute_consent_notice:
    'तपाईं सहमत हुनुभयो भने बाटोको दूरी र लाग्ने समय निकाल्न तपाईंको घर र कामको अन्दाजी ठाउँ Geoapify भन्ने बाहिरी कम्पनीलाई पठाइन्छ। पठाउनुअघि घरको ठाउँ करिब 100 मिटरसम्म फरक पर्ने गरी मिलाइन्छ। तैपनि तपाईं कता बस्नुहुन्छ भन्ने मोटामोटी थाहा हुन सक्छ। जुनसुकै बेला सहमति फिर्ता लिन सकिन्छ, तर पठाइसकेको जानकारी फिर्ता हुँदैन। रोजगारदाताले यसबाट केही देख्दैनन्: तपाईंको ठाउँ, दूरी, लाग्ने समय वा तपाईं सहमत हुनुभयो कि भएन भन्ने पनि। प्रोफाइलमा राखेको ठाउँ यथावत् रहन्छ। सहमत नहुँदा तपाईंलाई मिल्ने काममा कुनै असर पर्दैन।',
  commute_confirmation_notice:
    'यो काम गर्ने ठाउँसम्म आउजाउ गर्न सक्नुहुन्छ भने रोजगारदातालाई भन्न सक्नुहुन्छ। भन्ने कि नभन्ने तपाईंको इच्छा हो। रोजगारदाताले यो कामका लागि तपाईंले पक्का गरेको कुरा मात्र देख्छन्। तपाईं कहाँ बस्नुहुन्छ, कति टाढा छ वा केमा जानुहुन्छ भन्ने देख्दैनन्। काम गर्ने ठाउँ वा रोजगारदाता बदलियो भने यो आफैँ हट्छ, र जुनसुकै बेला फिर्ता लिन सकिन्छ। Geoapify लाई दूरी निकाल्न दिने सहमतिसँग यसको सम्बन्ध छैन।',
  commute_confirm_action:
    'म यो ठाउँमा आउजाउ गर्न सक्छु',
  commute_withdraw_action:
    'पक्का गरेको कुरा फिर्ता लिनुहोस्',
  commute_confirmation_active:
    'यो ठाउँमा आउजाउ गर्न सक्छु भनेर तपाईंले पक्का गर्नुभएको छ। रोजगारदाताले यो देख्न सक्छन्।',
  commute_confirmation_none:
    'यो ठाउँमा आउजाउ गर्न सक्छु भनेर तपाईंले पक्का गर्नुभएको छैन।',
  commute_confirmation_workplace_changed:
    'यो कामको ठाउँ वा रोजगारदाता बदलिएको छ, त्यसैले तपाईंले पहिले पक्का गरेको कुरा हट्यो। कामको नयाँ जानकारी हेर्नुहोस्, र त्यहाँ आउजाउ गर्न सक्नुहुन्छ भने फेरि पक्का गर्नुहोस्।',
  commute_confirmation_place_changed:
    'काम गर्ने ठाउँ वा रोजगारदाता भर्खरै बदलियो। पक्का गर्नुअघि कामको नयाँ जानकारी हेर्नुहोस्।',
  commute_confirmation_job_closed:
    'अहिले यो कामका लागि आउजाउ पक्का गर्न मिल्दैन।',
  commute_confirmed:
    'यो ठाउँमा आउजाउ गर्न सक्छु भनेर कामदारले पक्का गर्नुभएको छ।',
  commute_not_confirmed:
    'यो ठाउँमा आउजाउ गर्न सक्ने कुरा पक्का गरिएको छैन।',
  cv_language_unsupported: 'सीभीको भाषा नेपाली वा अङ्ग्रेजी छान्नुहोस्।',
  cv_pdf_nepali_unavailable:
    'अहिले नेपाली सीभी डाउनलोड गर्न मिल्दैन। यही पेजमा हेर्न वा अङ्ग्रेजीमा डाउनलोड गर्न मिल्छ।',
  cv_pdf_unavailable:
    'तपाईंको सीभीमा भएका नेपाली वा अरू विशेष अक्षर अहिले PDF मा देखाउन सकिएन। सीभी यही पेजमा भने हेर्न मिल्छ।',
  photo_busy: 'अहिले धेरै फोटो आइरहेका छन्। केही सेकेन्डपछि फेरि प्रयास गर्नुहोस्।',
  photo_invalid: 'यो फाइल फोटो होइन वा बिग्रिएको छ। अर्को फोटो छान्नुहोस्।',
  photo_type: 'JPG, PNG वा WebP फोटो राख्नुहोस्।',
  photo_type_mismatch: 'यो फाइल भनिएको किसिमको फोटो होइन। अर्को फोटो छान्नुहोस्।',
  photo_name_mismatch: 'फाइलको नामको अन्तिम भाग (जस्तै .jpg) र भित्रको फोटो मिलेन। अर्को फोटो छान्नुहोस्।',
  photo_file_too_large: 'प्रोफाइल फोटो 2 MB वा त्योभन्दा सानो हुनुपर्छ।',
  photo_dimensions: 'फोटो धेरै ठूलो छ। लम्बाइ वा चौडाइ 4096 px र जम्मा 16 मेगापिक्सेलभन्दा बढी हुनु हुँदैन।',
  photo_progressive_too_large:
    'यस्तो (progressive) JPG फोटो {{megapixels}} मेगापिक्सेलभन्दा ठूलो हुनु हुँदैन। सानो फोटो राख्नुहोस्, वा साधारण JPG बनाएर राख्नुहोस्।',
  photo_webp_too_large:
    'WebP फोटो {{megapixels}} मेगापिक्सेलभन्दा ठूलो हुनु हुँदैन। सानो फोटो वा JPG राख्नुहोस्।',
  photo_animated: 'चल्ने फोटो राख्न मिल्दैन। साधारण फोटो राख्नुहोस्।',
  skill_needs_letter: 'सीपमा कम्तीमा एउटा अक्षर हुनुपर्छ।',
  skill_too_long: 'सीपको नाम धेरै लामो भयो। बढीमा 150 अक्षर लेख्न मिल्छ।',
  too_many_skills: 'बढीमा 500 वटा सीप छान्न मिल्छ।',
  skills_not_available: 'छानेको कुनै सीप अब सूचीमा छैन (नम्बर: {{skill_ids}})। अर्को छान्नुहोस्।',
  analysis_text_too_long: 'बढीमा {{max_length}} अक्षर लेख्न मिल्छ।',
  analysis_not_confirmed:
    'लेखेको कुरामा नाम, फोन वा इमेल, पूरा ठेगाना, काम दिनेको नाम र गोप्य कुरा छैन भनेर पक्का गर्नुहोस्।',
  analysis_personal_details: 'एआईलाई पठाउनुअघि फोन, इमेल, लिङ्क र पूरा ठेगाना हटाउनुहोस्।',
  search_too_long: 'बढीमा 150 अक्षर लेखेर खोज्न मिल्छ।',
  filter_id_invalid: 'छानेको कुरा मिलेन। फेरि छान्नुहोस्।',
  job_not_found: 'काम भेटिएन।',
  job_deadline_after_start: 'आवेदन दिने अन्तिम समय काम सुरु हुनुभन्दा अघि हुनुपर्छ।',
  job_deadline_past: 'आवेदन दिने अन्तिम समय बितिसकेको राख्न मिल्दैन।',
  job_subcategory_mismatch: 'यो काम छानेको क्षेत्रभित्र पर्दैन।',
  job_skills_outside_subcategory: 'सबै सीप छानेको क्षेत्रभित्रको कामकै हुनुपर्छ। नमिलेका सीप: {{skills}}।',
  job_skills_need_replacing:
    'क्षेत्रभित्रको काम फेर्दा सीप पनि फेरि छान्नुहोस्, किनभने अहिलेका सीप अर्को कामका हुन्।',
  job_skills_in_both_lists:
    'एउटै सीप “चाहिने” र “भए राम्रो” दुवैमा राख्न मिल्दैन: {{skills}}। एउटा सूचीबाट हटाउनुहोस्।',
  job_reopen_not_allowed: 'बन्द गरेको काम फेरि खोल्न मिल्दैन।',
  job_update_owner_only: 'काम राख्ने रोजगारदाताले मात्र यो काम बदल्न मिल्छ।',
  job_delete_owner_only: 'काम राख्ने रोजगारदाताले मात्र यो काम हटाउन मिल्छ।',
  job_has_history: 'यो काममा आवेदन आइसकेको हुनाले हटाउन मिल्दैन। बरु काम बन्द गर्नुहोस्।',
  job_applications_owner_only: 'काम राख्ने रोजगारदाताले मात्र यसका आवेदन हेर्न मिल्छ।',
  job_candidates_owner_only: 'काम राख्ने रोजगारदाताले मात्र यसका कामदार हेर्न मिल्छ।',
  job_recommendations_owner_only: 'काम राख्ने रोजगारदाताले मात्र यसलाई मिल्ने कामदार हेर्न मिल्छ।',
  query_not_number: '{{name}} मा अङ्क हुनुपर्छ।',
  query_not_finite: '{{name}} मा सही अङ्क हुनुपर्छ।',
  query_not_integer: '{{name}} मा पूरा अङ्क हुनुपर्छ।',
  query_too_small: '{{name}} कम्तीमा {{min_value}} हुनुपर्छ।',
  query_too_large: '{{name}} बढीमा {{max_value}} हुनुपर्छ।',
  query_out_of_range: '{{name}} {{min_value}} देखि {{max_value}} सम्म हुनुपर्छ।',
  query_not_a_choice: '{{name}} मा यो छान्न मिल्दैन।',
  query_not_supported: '{{name}} यहाँ प्रयोग गर्न मिल्दैन।',
  query_coordinates_incomplete: 'ठाउँ पूरा भएन। latitude र longitude दुवै चाहिन्छ।',
  query_distance_needs_location:
    'दूरी हेरेर खोज्न ठाउँ चाहिन्छ। अहिले भएको ठाउँ दिनुहोस्, वा प्रोफाइलमा ठाउँ राख्नुहोस्।',
  query_distance_needs_profile:
    'दूरी हेरेर काम खोज्न कामदारको खाता र प्रोफाइल चाहिन्छ। अर्को ठाउँबाट खोज्न काम खोज्ने ठाउँमा त्यो ठाउँ राख्नुहोस्।',
  road_browse_off:
    'अहिले बाटोको दूरी हेरेर काम खोज्न मिल्दैन।',
  road_browse_notice:
    'बाटोको दूरी हेरेर नजिकको काम खोज्दा तपाईंले राखेको ठाउँ Geoapify भन्ने बाहिरी कम्पनीलाई पठाइन्छ। पठाउनुअघि त्यो ठाउँ करिब 1 किलोमिटरसम्म फरक पर्ने गरी मिलाइन्छ। तैपनि तपाईं कता हुनुहुन्छ भन्ने मोटामोटी थाहा हुन सक्छ। यो ठाउँ यही खोजीका लागि मात्र हो: हामी यसलाई सेभ गर्दैनौँ, र तपाईंको प्रोफाइल पनि बदलिँदैन। ठाउँ नराखी पनि काम हेर्न सकिन्छ।',
  commute_state_verified:
    'बाटोको दूरी थाहा छ।',
  commute_state_no_route:
    'यसरी जाने बाटो नक्सामा भेटिएन। तर बाटो हुन पनि सक्छ।',
  commute_state_imprecise:
    'यो ठाउँ नक्सामा भएको बाटोबाट टाढा छ, त्यसैले दूरी थाहा भएन।',
  commute_state_snap_unknown:
    'यो ठाउँमा कुन बाटोबाट पुगिन्छ भन्ने स्पष्ट छैन, त्यसैले दूरी थाहा भएन।',
  commute_state_too_far:
    'यो ठाउँ धेरै टाढा छ, त्यसैले बाटोको दूरी निकाल्न मिल्दैन।',
  commute_state_no_consent:
    'दूरी निकाल्न Geoapify लाई ठाउँ पठाउने सहमति तपाईंले दिनुभएको छैन। चाहनुहुन्छ भने प्रोफाइलमा गएर सहमति दिन सक्नुहुन्छ।',
  commute_state_no_location:
    'दूरी हेर्न प्रोफाइलमा आफ्नो ठाउँ राख्नुहोस्।',
  commute_state_mode_unspecified:
    'दूरी हेर्न तपाईं केमा जानुहुन्छ, छान्नुहोस्।',
  commute_state_mode_unsupported:
    'बस, माइक्रोजस्ता सार्वजनिक सवारीको दूरी निकाल्न मिल्दैन।',
  commute_state_budget_exhausted:
    'आज दूरी निकाल्न मिल्ने सीमा सकियो। भोलि फेरि प्रयास गर्नुहोस्।',
  commute_state_temporarily_unavailable:
    'अहिले दूरी निकाल्न सकिएन। केही बेरपछि फेरि प्रयास गर्नुहोस्।',
  commute_state_not_checked:
    'दूरी अझै निकालिएको छैन।',
  commute_state_not_calculated:
    'तपाईंले आवेदन दिइसकेको काम, वा तपाईं अहिले काम गर्न नसक्ने अवस्थामा हुँदा दूरी निकालिँदैन।',
  commute_state_visitor_limit:
    'दूरी हेरेर धेरै पटक खोजियो। केही बेर पर्खनुहोस्, वा दूरी नहेरी काम हेर्नुहोस्।',
  commute_ranking_complete:
    'दूरीले फरक पार्न सक्ने सबै काम हेरियो।',
  commute_ranking_limited:
    'केही काम मात्र हेरियो। अझ मिल्ने अरू काम पनि हुन सक्छन्।',
  commute_ranking_interrupted:
    'सबै दूरी निकाल्न सकिएन। अझ मिल्ने अरू काम पनि हुन सक्छन्।',
  commute_ranking_without_commute:
    'यी काम दूरी नहेरी देखाइएका हुन्।',
  application_not_found: 'आवेदन भेटिएन।',
  application_gone: 'यो आवेदन अब छैन।',
  application_not_participant: 'यो आवेदन तपाईंसँग सम्बन्धित छैन।',
  application_job_closed: 'यो काममा अहिले आवेदन दिन मिल्दैन।',
  application_deadline_passed: 'यो काममा आवेदन दिने समय सकियो।',
  application_duplicate: 'तपाईंले यो काममा आवेदन दिइसक्नुभयो।',
  application_transition_not_allowed: 'आवेदनको अवस्था “{{from_status}}” बाट “{{to_status}}” मा लैजान मिल्दैन।',
  rating_not_completed: 'काम सकिएपछि मात्र रेटिङ दिन मिल्छ।',
  rating_duplicate: 'तपाईंले यसको रेटिङ दिइसक्नुभयो।',
  match_required_skills: 'चाहिने {{total}} वटा सीपमध्ये {{matched}} वटा मिल्छ।',
  match_missing_required_skills: 'नभएका चाहिने सीप: {{skills}}।',
  match_preferred_skills: 'भए राम्रो मानिएका {{matched}} वटा सीप पनि मिल्छ।',
  match_distance: 'काम गर्ने ठाउँबाट {{distance_km}} किमि टाढा।',
  match_distance_unknown: 'कामदारको ठाउँ राखिएको छैन, त्यसैले दूरी निकाल्न सकिएन।',
  match_experience_met: 'चाहिने जति अनुभव छ।',
  match_experience_short:
    'अनुभव चाहिनेभन्दा कम छ: कामदारको {{worker_years}} वर्ष, चाहिने {{required_years}} वर्ष।',
  match_worker_available: 'कामदार अहिले काम गर्न सक्ने।',
  match_wage_met: 'कामको ज्याला कामदारले चाहेजति वा त्योभन्दा बढी छ।',
  match_wage_below: 'कामको ज्याला कामदारले चाहेभन्दा कम छ।',
  match_outside_travel_radius: 'काम कामदारले जान चाहेको दूरीभन्दा टाढा छ।',
  match_employer_verified: 'रोजगारदाताको प्रोफाइल प्रमाणित छ।',
  match_worker_contact_verified: 'कामदारको सम्पर्क प्रमाणित छ।',
  match_employer_completed_jobs_one: 'रोजगारदाताले Workforce Matching बाट {{count}} वटा काम पूरा गराएको छ।',
  match_employer_completed_jobs_other: 'रोजगारदाताले Workforce Matching बाट {{count}} वटा काम पूरा गराएको छ।',
  match_worker_completed_jobs_one: 'कामदारले Workforce Matching बाट {{count}} वटा काम पूरा गरेको छ।',
  match_worker_completed_jobs_other: 'कामदारले Workforce Matching बाट {{count}} वटा काम पूरा गरेको छ।',
  match_employer_rating_one: 'रोजगारदाताको औसत रेटिङ {{average}}/5 छ, {{count}} वटा रेटिङबाट।',
  match_employer_rating_other: 'रोजगारदाताको औसत रेटिङ {{average}}/5 छ, {{count}} वटा रेटिङबाट।',
  match_worker_rating_one: 'कामदारको औसत रेटिङ {{average}}/5 छ, {{count}} वटा रेटिङबाट।',
  match_worker_rating_other: 'कामदारको औसत रेटिङ {{average}}/5 छ, {{count}} वटा रेटिङबाट।',
  advisory_learn_skill_one:
    '{{skill}} सिक्नुभयो भने, यो सीप चाहिने र थोरै मात्र नपुगेको {{count}} वटा काम तपाईंसँग अझ राम्ररी मिल्न सक्छ।',
  advisory_learn_skill_other:
    '{{skill}} सिक्नुभयो भने, यो सीप चाहिने र थोरै मात्र नपुगेका {{count}} वटा काम तपाईंसँग अझ राम्ररी मिल्न सक्छन्।',
  advisory_learn_skill_checked_one:
    'हेरिएका काममध्ये, {{skill}} सिक्नुभयो भने, यो सीप चाहिने र थोरै मात्र नपुगेको {{count}} वटा काम तपाईंसँग अझ राम्ररी मिल्न सक्छ।',
  advisory_learn_skill_checked_other:
    'हेरिएका काममध्ये, {{skill}} सिक्नुभयो भने, यो सीप चाहिने र थोरै मात्र नपुगेका {{count}} वटा काम तपाईंसँग अझ राम्ररी मिल्न सक्छन्।',
}

export const serverStatus: Translation<typeof en.serverStatus> = {
  APPLIED: 'आवेदन दिइएको',
  SHORTLISTED: 'पहिलो छनोटमा परेको',
  CONTACTED: 'सम्पर्क गरिएको',
  HIRED: 'काममा लगाइएको',
  COMPLETED: 'काम सकिएको',
  REJECTED: 'छानिएन',
  WITHDRAWN: 'फिर्ता लिएको',
  CANCELLED: 'रद्द गरेको',
}
