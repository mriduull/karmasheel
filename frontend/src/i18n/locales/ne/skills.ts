import type { Translation } from '../../types'
import type * as en from '../en/skills'

export const skills: Translation<typeof en.skills> = {
  add: 'थप्नुहोस्',
  placeholder: 'जस्तै: House Wiring, ghar wiring',
  waitingToSave: '{{label}} — सेभ हुन बाँकी',
  remove: '{{skill}} हटाउनुहोस्',
  pendingReview:
    'अझै पठाइएको छैन। तपाईंले सेभ गरेपछि {{skills}} हाम्रो टोलीलाई हेर्न पठाइन्छ। यसले काम मिलाउने सीप थप्दैन।',
  percentMatch: '{{percent}}% मिल्छ',
  use: '{{skill}} राख्नुहोस्',
  otherMatches: 'अरू मिल्ने सीप',
  unmatched: {
    title_one: 'यो सीप कुन हो भनेर हामीले पक्का गर्न सकेनौं:',
    title_other: 'यी सीप कुन हुन् भनेर हामीले पक्का गर्न सकेनौं:',
    body: 'हाम्रो टोलीले हेर्नेछ, त्यसपछि यो मिलेको सीपमा देखिन सक्छ।',
  },
  submitted: {
    title: 'हेर्न पठाइयो',
    body_one: 'हाम्रो टोलीलाई हेर्न पठाइयो। यो काम मिलाउने सीपका रूपमा सेभ भएको छैन।',
    body_other: 'हाम्रो टोलीलाई हेर्न पठाइयो। यी काम मिलाउने सीपका रूपमा सेभ भएका छैनन्।',
  },
  picker: {
    title: 'सूचीबाट सीप छान्नुहोस्',
    search: 'सीप वा काम खोज्नुहोस्',
    searchHint: 'नेपाली, अंग्रेजी वा रोमन नेपालीमा लेख्नुहोस्। तलको सूचीबाट पनि छान्न सकिन्छ।',
    searching: 'खोज्दै छ…',
    searchFailed: 'खोज्न सकिएन। तलको सूचीबाट छान्नुहोस्।',
    noResults: 'केही भेटिएन। अर्को शब्द लेख्नुहोस्, वा तलको सूचीबाट छान्नुहोस्।',
    results: 'भेटिएका सीप र काम',
    moreResults: 'सुरुका {{max}} वटा सीप मात्र देखाइएको छ। अझ मिल्ने सीप खोज्न थप लेख्नुहोस्।',
    openArea: '{{area}} का सीप हेर्नुहोस्',
    loading: 'सीपको सूची आउँदै छ, एकछिन पर्खनुहोस्…',
    failed: 'सीपको सूची ल्याउन सकिएन।',
    category: 'कामको क्षेत्र',
    subcategory: 'क्षेत्रभित्रको काम',
    skill: 'सीप',
    selectCategory: 'कामको क्षेत्र छान्नुहोस्',
    selectSubcategory: 'क्षेत्रभित्रको काम छान्नुहोस्',
    selectSkill: 'सीप छान्नुहोस्',
    select: 'यो सीप छान्नुहोस्',
  },
  review: {
    label: '{{term}} सँग मिलाइएको सीप हेर्नुहोस्',
    title: 'आफैं मिलाइएको यो सीप ठीक छ?',
    matched: '“<term/>” लाई <skill/> सँग मिलाइयो।',
    matchedPercent: '“<term/>” लाई <skill/> सँग मिलाइयो ({{percent}}% मिल्छ)।',
    similar: 'उस्तै सीप',
    keep: 'ठीक छ, यही राख्नुहोस्',
    chooseAnother: 'अर्को सीप छान्नुहोस्',
    sendForReview: 'यो हटाएर मैले लेखेको हेर्न पठाउनुहोस्',
    notThis: 'मैले भनेको यो होइन',
  },
  inference: {
    label: 'चिनिएका सीप',
    possible: 'यो हुन सक्छ: {{skill}}',
    howMatched: 'कसरी मिल्यो, हेर्न यहाँ थिच्नुहोस्',
    entered:
      'तपाईंले <term>“<name/>”</term> लेख्नुभयो। यो <skill/> सँग {{percent}}% मिल्यो।',
    enteredAlias:
      'तपाईंले <term>“<name/>”</term> लेख्नुभयो। यो <skill/> सँग {{percent}}% मिल्यो, किनकि यो त्यही सीपको अर्को नाम हो।',
    enteredReordered:
      'तपाईंले <term>“<name/>”</term> लेख्नुभयो। यो <skill/> सँग {{percent}}% मिल्यो, किनकि शब्द उही छन्, क्रम मात्र फरक छ।',
    enteredTypo:
      'तपाईंले <term>“<name/>”</term> लेख्नुभयो। यो <skill/> सँग {{percent}}% मिल्यो। लेखाइ अलि फरक भए पनि मिलाइएको हो।',
    taxonomy: 'कामको क्षेत्र: <path><category/> — <subcategory/></path>',
    differentSubcategory: 'यो सीप तपाईंले छानेको कामको क्षेत्रभन्दा फरक क्षेत्रको हो।',
    others: 'अरू मिल्न सक्ने सीप',
    useSuggested: '{{skill}} सीप राख्नुहोस्',
  },
  suggestions: {
    tooMany: 'एक पटकमा बढीमा {{max}} वटा नयाँ सीप सेभ गर्न मिल्छ।',
    checking: 'मिल्ने सीप खोज्दै छौं, एकछिन पर्खनुहोस्…',
    failed: 'मिल्ने सीप खोज्न सकिएन। तपाईं आफैं सीप छान्न वा सेभ गर्न सक्नुहुन्छ।',
    label: '{{term}} सँग मिल्ने सीप',
    none: '“{{term}}” सँग मिल्ने सीप भेटिएन',
    best: '“{{term}}” सँग सबैभन्दा मिल्ने सीप',
    possible: '“{{term}}” सँग मिल्न सक्ने सीप',
    reviewHint: 'सेभ गरेपछि यो शब्द हाम्रो टोलीलाई हेर्न पठाइन्छ।',
  },
}
