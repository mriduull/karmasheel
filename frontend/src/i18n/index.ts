import i18next from 'i18next'
import { initReactI18next } from 'react-i18next'
import { DEFAULT_LANGUAGE, languageStorage, toLanguage, type Language } from './language'
import { en } from './locales/en'
import { ne } from './locales/ne'

// Both catalogs ship with the app: switching needs no request, and no text is
// ever sent to a translation service. docs/LOCALIZATION.md explains the setup.
void i18next.use(initReactI18next).init({
  resources: { en: { translation: en }, ne: { translation: ne } },
  lng: languageStorage.get(),
  supportedLngs: ['en', 'ne'],
  fallbackLng: DEFAULT_LANGUAGE,
  interpolation: { escapeValue: false },
})

function updateDocumentLanguage(language: string) {
  document.documentElement.lang = toLanguage(language)
  document.title = i18next.t('brand.name')
}
updateDocumentLanguage(i18next.language)
i18next.on('languageChanged', updateDocumentLanguage)

export function setLanguage(language: Language): void {
  languageStorage.set(language)
  void i18next.changeLanguage(language)
}

export default i18next
