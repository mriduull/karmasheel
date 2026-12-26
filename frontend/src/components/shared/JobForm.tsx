import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createJob, fetchMyJobs, updateJob } from '@/api/endpoints/jobs'
import { inferJobTaxonomy } from '@/api/endpoints/taxonomy'
import { ApiError, toBannerMessage, toFieldErrors } from '@/api/errors'
import { MY_JOBS_QUERY_KEY } from '@/hooks/useMyJobs'
import { ownerJobQueryKey } from '@/hooks/useOwnerJob'
import { useEmployerProfile } from '@/hooks/useEmployerProfile'
import {
  isDeadlineInPast,
  isDeadlineOnOrAfterScheduledStart,
  isValidJobLocation,
  jobFormSchema,
  type JobFormValues,
} from '@/validation/job'
import { fromDatetimeLocalInputValue, toDatetimeLocalInputValue } from '@/lib/formatters'
import { includesSkill, replaceSkill, withoutSkills } from '@/lib/skillNames'
import { useSkillLabels } from '@/hooks/useSkillLabels'
import { subcategoryName, taxonomyName } from '@/i18n/taxonomy'
import type { EmployerJobPost, WageType, WorkType } from '@/types/job'
import type { LocationValue } from '@/types/location'
import type { JobTaxonomyInferenceRequest, JobTaxonomyMatchedTerm, OccupationalRequirement } from '@/types/taxonomy'
import { TextField } from '@/components/primitives/TextField'
import { Button } from '@/components/primitives/Button'
import { ErrorBanner } from '@/components/primitives/ErrorBanner'
import { CategorySelect } from './CategorySelect'
import { SubcategorySelect } from './SubcategorySelect'
import { SkillChipInput, type SkillChipInputHandle } from './SkillChipInput'
import { LocationPicker } from './LocationPicker'
import { JobFormSection } from './JobFormSection'
import { JobSkillDecisionScreen } from './JobSkillDecisionScreen'
import { JobSkillInferenceResults } from './JobSkillInferenceResults'
import { NaturalLanguageSkillAssistant } from './NaturalLanguageSkillAssistant'
import type { LocalizedText } from '@/i18n/messages'
import { useFormatters } from '@/lib/useFormatters'
import { textLanguage } from '@/i18n/language'
import { fieldErrorText } from '@/i18n/messages'
import { validationKey } from '@/i18n/messages'

const WAGE_TYPES: WageType[] = ['HOURLY', 'DAILY', 'MONTHLY', 'FIXED']
const WORK_TYPES: WorkType[] = ['FULL_TIME', 'PART_TIME', 'CONTRACT', 'ONE_TIME']

interface JobFormProps {
  mode: 'create' | 'edit'
  /** Required (and used to prefill every field) in edit mode. */
  job?: EmployerJobPost
}

function jobFormValues(job?: EmployerJobPost, clearDates = false): JobFormValues {
  return {
    title: job?.title ?? '',
    description: job?.description ?? '',
    category: job ? String(job.category) : '',
    subcategory: job ? String(job.subcategory) : '',
    wage_type: job?.wage_type ?? 'DAILY',
    wage_amount: job?.wage_amount ?? '',
    work_type: job?.work_type ?? 'ONE_TIME',
    required_experience_years: job ? String(job.required_experience_years) : '0',
    number_of_workers_required: job ? String(job.number_of_workers_required) : '1',
    scheduled_datetime:
      !clearDates && job?.scheduled_datetime
        ? toDatetimeLocalInputValue(job.scheduled_datetime)
        : '',
    duration_days:
      job?.duration_days !== null && job?.duration_days !== undefined
        ? String(job.duration_days)
        : '',
    application_deadline:
      !clearDates && job?.application_deadline
        ? toDatetimeLocalInputValue(job.application_deadline)
        : '',
  }
}

/**
 * One combined form for both `/employer/jobs/new` and
 * `/employer/jobs/:id/edit` — `POST /api/jobs/` has no concept of
 * partial creation, so unlike the Worker/Employer profile forms this is
 * a single submit covering every section, not independent per-section
 * PATCHes. Edit mode still uses `PATCH` (never `PUT`) as the safest
 * supported update behavior, sending every currently-displayed field
 * (not a true unchanged-fields-omitted partial, but still safe: it's
 * always the form's own current state, never a stale fragment).
 */
export function JobForm({ mode, job }: JobFormProps) {
  const { t } = useTranslation()
  const format = useFormatters()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const requiredSkillsRef = useRef<SkillChipInputHandle>(null)
  const preferredSkillsRef = useRef<SkillChipInputHandle>(null)
  const [formError, setFormError] = useState<LocalizedText | null>(null)
  const [requiredSkills, setRequiredSkills] = useState<string[]>(
    () => job?.required_skills.map((skill) => skill.name) ?? [],
  )
  const [preferredSkills, setPreferredSkills] = useState<string[]>(
    () => job?.preferred_skills.map((skill) => skill.name) ?? [],
  )
  // Confirmed ESCO labels without a local skill: saved for review, never matched automatically.
  const [escoLabels, setEscoLabels] = useState<string[]>([])
  const { rememberSkills, skillLabel } = useSkillLabels([
    ...(job?.required_skills ?? []),
    ...(job?.preferred_skills ?? []),
  ])
  // An ESCO label keeps its official English text, even if a local skill has the same name.
  const chipLabel = (name: string) => (includesSkill(escoLabels, name) ? name : skillLabel(name))
  const [submittedReviewTerms, setSubmittedReviewTerms] = useState<string[]>([])
  const [savedJob, setSavedJob] = useState<EmployerJobPost | null>(null)
  const [inferenceInput, setInferenceInput] = useState<JobTaxonomyInferenceRequest | null>(null)
  const [selectedPreviousJobId, setSelectedPreviousJobId] = useState('')
  const [duplicatedTitle, setDuplicatedTitle] = useState<string | null>(null)
  const [location, setLocation] = useState<LocationValue | null>(() =>
    job
      ? {
          address: job.address,
          latitude: Number(job.latitude),
          longitude: Number(job.longitude),
          placeId: null,
        }
      : null,
  )
  const [isLocationMissing, setIsLocationMissing] = useState(false)

  const employerProfileQuery = useEmployerProfile()
  const employerProfile = employerProfileQuery.data
  const employerLocation: LocationValue | null =
    employerProfile && employerProfile.latitude !== null && employerProfile.longitude !== null
      ? {
          address: employerProfile.address,
          latitude: Number(employerProfile.latitude),
          longitude: Number(employerProfile.longitude),
          placeId: null,
        }
      : null

  const previousJobsQuery = useQuery({
    queryKey: MY_JOBS_QUERY_KEY,
    queryFn: fetchMyJobs,
    enabled: mode === 'create',
  })

  const {
    register,
    handleSubmit,
    watch,
    setValue,
    reset,
    formState: { errors, isSubmitting },
    setError,
  } = useForm<JobFormValues>({
    resolver: zodResolver(jobFormSchema),
    defaultValues: jobFormValues(job),
  })

  const categoryValue = watch('category')
  const subcategoryValue = watch('subcategory')
  const titleValue = watch('title')
  const descriptionValue = watch('description')

  useEffect(() => {
    const hasInferenceSignal =
      titleValue.trim() ||
      descriptionValue.trim() ||
      requiredSkills.length > 0 ||
      preferredSkills.length > 0

    if (!hasInferenceSignal) {
      setInferenceInput(null)
      return
    }

    const timeout = window.setTimeout(() => {
      setInferenceInput({
        title: titleValue,
        description: descriptionValue,
        required_skills: withoutSkills(requiredSkills, escoLabels),
        preferred_skills: withoutSkills(preferredSkills, escoLabels),
      })
    }, 350)

    return () => window.clearTimeout(timeout)
  }, [descriptionValue, escoLabels, preferredSkills, requiredSkills, titleValue])

  const inferenceQuery = useQuery({
    queryKey: ['taxonomy', 'infer-job-category', inferenceInput],
    queryFn: () => inferJobTaxonomy(inferenceInput as JobTaxonomyInferenceRequest),
    enabled: inferenceInput !== null,
  })

  const inference = inferenceQuery.data
  const inferredSubcategory = inference?.subcategory_name
    ? subcategoryName(t, { ...inference, subcategory_name: inference.subcategory_name })
    : ''

  useEffect(() => {
    if (!inference?.category || !inference.subcategory) return

    const hasExplicitSkillMatch = inference.matched_terms.some(
      (term) => term.source === 'required_skill' || term.source === 'preferred_skill',
    )

    if (!hasExplicitSkillMatch) return

    if (categoryValue !== String(inference.category)) {
      setValue('category', String(inference.category), { shouldValidate: true })
    }

    if (subcategoryValue !== String(inference.subcategory)) {
      setValue('subcategory', String(inference.subcategory), { shouldValidate: true })
    }
  }, [categoryValue, inference, setValue, subcategoryValue])

  const inferredSkillNames =
    inference?.matched_terms
      .filter((term) => term.subcategory === inference.subcategory)
      .filter((term, index, terms) => terms.findIndex((other) => other.skill_name === term.skill_name) === index)
      .map((term) => taxonomyName(t, { name: term.skill_name, name_ne: term.skill_name_ne })) ?? []
  const requiredSkillMatches =
    [...(inference?.matched_terms ?? []), ...(inference?.suggested_terms ?? [])]
      .filter((term) => term.source === 'required_skill')
  const preferredSkillMatches =
    [...(inference?.matched_terms ?? []), ...(inference?.suggested_terms ?? [])]
      .filter((term) => term.source === 'preferred_skill')

  /** A skill is either required or preferred: adding it to one list takes it out of the other. */
  const changeSkills = (kind: 'required' | 'preferred', next: string[]) => {
    const [previous, other, setSkills, setOther] =
      kind === 'required'
        ? ([requiredSkills, preferredSkills, setRequiredSkills, setPreferredSkills] as const)
        : ([preferredSkills, requiredSkills, setPreferredSkills, setRequiredSkills] as const)
    const added = withoutSkills(next, previous)
    setSkills(next)
    setOther((current) => withoutSkills(current, added))
    setEscoLabels((labels) => labels.filter((label) => includesSkill([...next, ...other], label)))
  }

  const acceptSuggestion = (name: string, requirement: OccupationalRequirement, escoOnly: boolean) => {
    const kind = requirement === 'preferred' ? 'preferred' : 'required'
    const skills = kind === 'preferred' ? preferredSkills : requiredSkills
    if (includesSkill(skills, name)) return
    changeSkills(kind, [...skills, name])
    // Moving a name between the lists does not change whether it is matched or sent for review.
    const isMove = includesSkill([...requiredSkills, ...preferredSkills], name)
    if (escoOnly && !isMove) setEscoLabels((labels) => [...withoutSkills(labels, [name]), name])
  }

  const selectMappedSkill = (
    match: JobTaxonomyMatchedTerm,
    skill: Parameters<typeof rememberSkills>[0][number],
    kind: 'required' | 'preferred',
  ) => {
    rememberSkills([skill])
    changeSkills(kind, replaceSkill(kind === 'required' ? requiredSkills : preferredSkills, match.term, skill.name))
  }

  const duplicatePreviousJob = () => {
    const previousJob = previousJobsQuery.data?.find(
      (candidate) => String(candidate.id) === selectedPreviousJobId,
    )
    if (!previousJob) return

    const nextRequiredSkills = previousJob.required_skills.map((skill) => skill.name)
    const nextPreferredSkills = previousJob.preferred_skills.map((skill) => skill.name)

    reset(jobFormValues(previousJob, true))
    setLocation({
      address: previousJob.address,
      latitude: Number(previousJob.latitude),
      longitude: Number(previousJob.longitude),
      placeId: null,
    })
    setIsLocationMissing(false)
    requiredSkillsRef.current?.clearDraft()
    preferredSkillsRef.current?.clearDraft()
    rememberSkills([...previousJob.required_skills, ...previousJob.preferred_skills])
    setRequiredSkills(nextRequiredSkills)
    setPreferredSkills(nextPreferredSkills)
    setEscoLabels([])
    setInferenceInput({
      title: previousJob.title,
      description: previousJob.description,
      required_skills: nextRequiredSkills,
      preferred_skills: nextPreferredSkills,
    })
    setFormError(null)
    setDuplicatedTitle(previousJob.title)
  }

  const onSubmit = async (values: JobFormValues) => {
    setFormError(null)

    if (!isValidJobLocation(location) || !location) {
      setIsLocationMissing(true)
      return
    }

    if (mode === 'create' && isDeadlineInPast(values.application_deadline)) {
      setError('application_deadline', { message: validationKey('validation.deadlinePast') })
      return
    }

    if (
      isDeadlineOnOrAfterScheduledStart(
        values.application_deadline,
        values.scheduled_datetime,
      )
    ) {
      setError('application_deadline', {
        message: validationKey('validation.deadlineAfterStart'),
      }, { shouldFocus: true })
      return
    }

    const requiredWithDraft = requiredSkillsRef.current?.commitDraft() ?? requiredSkills
    if (requiredWithDraft === null) return

    const preferredWithDraft = preferredSkillsRef.current?.commitDraft() ?? preferredSkills
    if (preferredWithDraft === null) return
    // A draft committed just now also leaves the other list.
    const newlyPreferred = withoutSkills(preferredWithDraft, preferredSkills)
    const newlyRequired = withoutSkills(requiredWithDraft, [...requiredSkills, ...newlyPreferred])
    const committedRequiredSkills = withoutSkills(requiredWithDraft, newlyPreferred)
    const committedPreferredSkills = withoutSkills(preferredWithDraft, newlyRequired)
    const reviewTerms = (skills: string[]) => skills.filter((skill) => includesSkill(escoLabels, skill))
    const requiredReviewTerms = reviewTerms(committedRequiredSkills)
    const preferredReviewTerms = reviewTerms(committedPreferredSkills)

    const payload = {
      title: values.title,
      category: Number(values.category),
      subcategory: Number(values.subcategory),
      description: values.description,
      address: location.address,
      latitude: location.latitude,
      longitude: location.longitude,
      required_experience_years: Number(values.required_experience_years),
      wage_type: values.wage_type,
      wage_amount: Number(values.wage_amount),
      work_type: values.work_type,
      scheduled_datetime: values.scheduled_datetime
        ? fromDatetimeLocalInputValue(values.scheduled_datetime)
        : null,
      duration_days: values.duration_days === '' ? null : Number(values.duration_days),
      number_of_workers_required: Number(values.number_of_workers_required),
      application_deadline: values.application_deadline
        ? fromDatetimeLocalInputValue(values.application_deadline)
        : null,
      required_skills_input: withoutSkills(committedRequiredSkills, escoLabels),
      preferred_skills_input: withoutSkills(committedPreferredSkills, escoLabels),
      ...(requiredReviewTerms.length > 0 ? { required_skills_review_input: requiredReviewTerms } : {}),
      ...(preferredReviewTerms.length > 0 ? { preferred_skills_review_input: preferredReviewTerms } : {}),
    }

    try {
      const result = mode === 'create' ? await createJob(payload) : await updateJob(job!.id, payload)

      await queryClient.invalidateQueries({ queryKey: MY_JOBS_QUERY_KEY })
      queryClient.setQueryData(ownerJobQueryKey(result.id), result)

      const hasReviewableMatches = [
        ...result.required_skill_matches,
        ...result.preferred_skill_matches,
      ].some((match) => match.matched_skill !== null && match.method !== 'exact_name')

      if (result.unmatched_required_terms.length > 0 || result.unmatched_preferred_terms.length > 0 || hasReviewableMatches) {
        // Stay on this screen long enough for the unmatched-term notice
        // to actually be seen, rather than redirecting it away instantly.
        setSubmittedReviewTerms([...requiredReviewTerms, ...preferredReviewTerms])
        setSavedJob(result)
      } else {
        navigate(`/employer/jobs/${result.id}`, { replace: true })
      }
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 403) {
          setFormError({ text: (t) => (error.detail ? toBannerMessage(error, t) : t('jobForm.onlyVerified')) })
          return
        }

        const fieldErrors = toFieldErrors(error)
        if (fieldErrors) {
          const knownFields = new Set(Object.keys(jobFormSchema.shape))
          for (const [field, message] of Object.entries(fieldErrors)) {
            if (knownFields.has(field)) {
              setError(field as keyof JobFormValues, { type: 'server', message })
            } else {
              setFormError({ text: (t) => fieldErrorText(t, message) ?? '' })
            }
          }
        } else {
          setFormError({ text: (t) => toBannerMessage(error, t) })
        }
      } else {
        setFormError({ text: (t) => t('errors.generic') })
      }
    }
  }

  // Location isn't RHF-registered (see the `location` state above), so
  // react-hook-form's own `handleSubmit` never sees it — without this
  // wrapper, a missing location would only surface once every other field
  // already passed validation, instead of alongside them on the same click.
  const handleFormSubmit = (event: FormEvent<HTMLFormElement>) => {
    setIsLocationMissing(!(location && isValidJobLocation(location)))
    return handleSubmit(onSubmit)(event)
  }

  if (savedJob) {
    return <JobSkillDecisionScreen job={savedJob} wasCreated={mode === 'create'} submittedReviewTerms={submittedReviewTerms} />
  }

  return (
    <form onSubmit={handleFormSubmit} noValidate className="flex flex-col gap-6">
      {mode === 'create' && (
        <p className="text-sm text-text-secondary">
          {t('jobForm.noDraft')}
        </p>
      )}

      {formError && <ErrorBanner message={formError.text(t)} />}

      {mode === 'create' && (
        <JobFormSection
          title={t('jobForm.duplicate.title')}
          description={t('jobForm.duplicate.body')}
        >
          <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
            <div className="flex flex-1 flex-col gap-1">
              <label htmlFor="previous-job" className="text-base font-semibold text-text-primary">
                {t('jobForm.duplicate.previousJob')}
              </label>
              <select
                id="previous-job"
                value={selectedPreviousJobId}
                onChange={(event) => {
                  setSelectedPreviousJobId(event.target.value)
                  setDuplicatedTitle(null)
                }}
                disabled={previousJobsQuery.isPending || previousJobsQuery.isError}
                className="min-h-touch rounded-sm border border-text-secondary/30 bg-surface px-3 text-base text-text-primary focus:border-brand-primary disabled:opacity-60"
              >
                <option value="">
                  {previousJobsQuery.isPending
                    ? t('jobForm.duplicate.loading')
                    : t('jobForm.duplicate.select')}
                </option>
                {(previousJobsQuery.data ?? []).map((previousJob) => (
                  <option key={previousJob.id} value={previousJob.id} lang={textLanguage(previousJob.title)}>
                    {previousJob.title}
                  </option>
                ))}
              </select>
            </div>
            <Button
              type="button"
              variant="secondary"
              onClick={duplicatePreviousJob}
              disabled={!selectedPreviousJobId || previousJobsQuery.isPending}
            >
              {t('jobForm.duplicate.use')}
            </Button>
          </div>
          {previousJobsQuery.isSuccess && previousJobsQuery.data.length === 0 && (
            <p className="text-sm text-text-secondary">{t('jobForm.duplicate.none')}</p>
          )}
          {previousJobsQuery.isError && (
            <p role="alert" className="text-sm font-medium text-danger-text">
              {t('jobForm.duplicate.failed')}
            </p>
          )}
          {duplicatedTitle !== null && (
            <p role="status" className="text-sm font-medium text-success-text">
              {t('jobForm.duplicate.copied', { title: duplicatedTitle })}
            </p>
          )}
        </JobFormSection>
      )}

      <JobFormSection title={t('jobForm.basics.title')}>
        <TextField label={t('jobForm.basics.jobTitle')} error={fieldErrorText(t, errors.title?.message)} {...register('title')} />
        <div className="flex flex-col gap-1">
          <label htmlFor="job-description" className="text-base font-semibold text-text-primary">
            {t('jobForm.basics.description')}
          </label>
          <textarea
            id="job-description"
            rows={5}
            aria-invalid={Boolean(errors.description)}
            aria-describedby={errors.description ? 'job-description-error' : undefined}
            className="rounded-sm border border-text-secondary/30 bg-surface px-3 py-2 text-base text-text-primary focus:border-brand-primary"
            {...register('description')}
          />
          {errors.description && (
            <span id="job-description-error" role="alert" className="text-sm font-medium text-danger-text">
              {fieldErrorText(t, errors.description.message)}
            </span>
          )}
        </div>
        <div className="flex flex-col gap-4 rounded-md border border-text-secondary/10 bg-surface-muted p-4">
          <div>
            <h3 className="text-base font-semibold text-text-primary">{t('jobForm.basics.skills')}</h3>
            <p className="mt-1 text-sm text-text-secondary">
              {t('jobForm.basics.skillsHint')}
            </p>
          </div>
          <NaturalLanguageSkillAssistant
            context="job"
            onAcceptSkill={acceptSuggestion}
            onAcceptLocalSkill={(skill) => rememberSkills([skill])}
            isPendingReview={(name) =>
              includesSkill([...requiredSkills, ...preferredSkills], name) && includesSkill(escoLabels, name)
            }
            selectedAs={(name) =>
              includesSkill(requiredSkills, name) ? 'required' : includesSkill(preferredSkills, name) ? 'preferred' : null
            }
          />
          <SkillChipInput ref={requiredSkillsRef} label={t('jobForm.basics.requiredSkills')} value={requiredSkills} onChange={(next) => changeSkills('required', next)} reviewOnly={escoLabels} valueLabel={chipLabel} />
          <JobSkillInferenceResults
            matches={requiredSkillMatches}
            selectedSubcategoryId={subcategoryValue ? Number(subcategoryValue) : null}
            onSelectSkill={(match, skill) => selectMappedSkill(match, skill, 'required')}
            termLabel={chipLabel}
          />
          <SkillChipInput ref={preferredSkillsRef} label={t('jobForm.basics.preferredSkills')} value={preferredSkills} onChange={(next) => changeSkills('preferred', next)} reviewOnly={escoLabels} valueLabel={chipLabel} />
          <JobSkillInferenceResults
            matches={preferredSkillMatches}
            selectedSubcategoryId={subcategoryValue ? Number(subcategoryValue) : null}
            onSelectSkill={(match, skill) => selectMappedSkill(match, skill, 'preferred')}
            termLabel={chipLabel}
          />
        </div>
        <CategorySelect
          value={categoryValue ? Number(categoryValue) : null}
          onChange={(id) => {
            setValue('category', id ? String(id) : '', { shouldValidate: true })
            setValue('subcategory', '', { shouldValidate: false })
          }}
        />
        {errors.category && (
          <p role="alert" className="text-sm font-medium text-danger-text">
            {fieldErrorText(t, errors.category.message)}
          </p>
        )}
        <SubcategorySelect
          categoryId={categoryValue ? Number(categoryValue) : null}
          value={subcategoryValue ? Number(subcategoryValue) : null}
          onChange={(id) => setValue('subcategory', id ? String(id) : '', { shouldValidate: true })}
        />
        {inference?.subcategory && subcategoryValue === String(inference.subcategory) && (
          <p className="text-sm font-medium text-success-text">
            {inferredSkillNames.length > 0
              ? t('jobForm.basics.autoSelectedFrom', {
                  subcategory: inferredSubcategory,
                  skills: inferredSkillNames.join(', '),
                })
              : t('jobForm.basics.autoSelected', { subcategory: inferredSubcategory })}
          </p>
        )}
        {errors.subcategory && (
          <p role="alert" className="text-sm font-medium text-danger-text">
            {fieldErrorText(t, errors.subcategory.message)}
          </p>
        )}
      </JobFormSection>

      <JobFormSection title={t('jobForm.location.title')}>
        {employerLocation && (
          <Button
            type="button"
            variant="secondary"
            className="self-start"
            onClick={() => {
              setLocation(employerLocation)
              setIsLocationMissing(false)
            }}
          >
            {t('jobForm.location.useProfile')}
          </Button>
        )}
        <LocationPicker
          label={t('jobForm.location.label')}
          description={t('jobForm.location.hint')}
          value={location}
          onChange={(value) => {
            setLocation(value)
            setIsLocationMissing(false)
          }}
          error={isLocationMissing ? t('validation.jobLocationRequired') : undefined}
        />
      </JobFormSection>

      <JobFormSection title={t('jobForm.terms.title')}>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-1">
            <label htmlFor="wage_type" className="text-base font-semibold text-text-primary">
              {t('jobForm.terms.wageType')}
            </label>
            <select
              id="wage_type"
              className="min-h-touch rounded-sm border border-text-secondary/30 bg-surface px-3 text-base text-text-primary focus:border-brand-primary"
              {...register('wage_type')}
            >
              {WAGE_TYPES.map((type) => (
                <option key={type} value={type}>
                  {format.wageType(type)}
                </option>
              ))}
            </select>
          </div>
          <TextField
            label={t('jobForm.terms.wageAmount')}
            inputMode="decimal"
            hint={t('jobForm.terms.currency')}
            error={fieldErrorText(t, errors.wage_amount?.message)}
            {...register('wage_amount')}
          />
          <div className="flex flex-col gap-1">
            <label htmlFor="work_type" className="text-base font-semibold text-text-primary">
              {t('match.workType')}
            </label>
            <select
              id="work_type"
              className="min-h-touch rounded-sm border border-text-secondary/30 bg-surface px-3 text-base text-text-primary focus:border-brand-primary"
              {...register('work_type')}
            >
              {WORK_TYPES.map((type) => (
                <option key={type} value={type}>
                  {format.workType(type)}
                </option>
              ))}
            </select>
          </div>
          <TextField
            label={t('jobForm.terms.experience')}
            inputMode="numeric"
            error={fieldErrorText(t, errors.required_experience_years?.message)}
            {...register('required_experience_years')}
          />
          <TextField
            label={t('jobForm.terms.workers')}
            inputMode="numeric"
            error={fieldErrorText(t, errors.number_of_workers_required?.message)}
            {...register('number_of_workers_required')}
          />
          <TextField
            label={t('jobForm.terms.start')}
            type="datetime-local"
            hint={t('jobForm.terms.optional')}
            error={fieldErrorText(t, errors.scheduled_datetime?.message)}
            {...register('scheduled_datetime')}
          />
          <TextField
            label={t('jobForm.terms.duration')}
            inputMode="numeric"
            hint={t('jobForm.terms.optionalClear')}
            error={fieldErrorText(t, errors.duration_days?.message)}
            {...register('duration_days')}
          />
          <TextField
            label={t('jobForm.terms.deadline')}
            type="datetime-local"
            hint={t('jobForm.terms.optional')}
            error={fieldErrorText(t, errors.application_deadline?.message)}
            {...register('application_deadline')}
          />
        </div>
      </JobFormSection>

      <Button type="submit" variant="primary" isLoading={isSubmitting} className="self-start">
        {mode === 'create' ? t('jobForm.publish') : t('jobForm.save')}
      </Button>
    </form>
  )
}
