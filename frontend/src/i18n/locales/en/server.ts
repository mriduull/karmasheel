/** The API's messages by code: backend/config/api_messages.json in i18next
 * form. tests/apiMessages.test.ts keeps the two the same, so a message reads the
 * same whether it comes from here or from the API. */
export const server = {
  field_required: 'This field is required.',
  field_null: 'This field may not be null.',
  field_blank: 'This field may not be blank.',
  text_too_long: 'Ensure this field has no more than {{max_length}} characters.',
  list_too_long: 'Ensure this field has no more than {{max_length}} elements.',
  number_invalid: 'A valid number is required.',
  integer_invalid: 'A valid integer is required.',
  number_too_small: 'Ensure this value is greater than or equal to {{min_value}}.',
  number_too_large: 'Ensure this value is less than or equal to {{max_value}}.',
  too_many_digits: 'Ensure that there are no more than {{max_digits}} digits in total.',
  too_many_decimal_places: 'Ensure that there are no more than {{max_decimal_places}} decimal places.',
  too_many_whole_digits:
    'Ensure that there are no more than {{max_whole_digits}} digits before the decimal point.',
  choice_invalid: '"{{value}}" is not a valid choice.',
  reference_not_found: 'Invalid pk "{{value}}" - object does not exist.',
  email_invalid: 'Enter a valid email address.',
  file_empty: 'The submitted file is empty.',
  file_name_too_long: 'Ensure this filename has at most {{max_length}} characters (it has {{length}}).',
  file_type_not_allowed:
    'File extension “{{extension}}” is not allowed. Allowed extensions are: {{allowed_extensions}}.',
  not_authenticated: 'Authentication credentials were not provided.',
  authentication_failed: 'Incorrect authentication credentials.',
  permission_denied: 'You do not have permission to perform this action.',
  not_found: 'Not found.',
  throttled: 'Request was throttled.',
  throttled_wait_one: 'Request was throttled. Expected available in {{count}} second.',
  throttled_wait_other: 'Request was throttled. Expected available in {{count}} seconds.',
  login_failed: 'No active account found with the given credentials',
  account_not_active: 'No active account found for the given token.',
  account_not_found: 'User not found',
  account_inactive: 'User is inactive',
  session_not_valid: 'Given token not valid for any token type',
  token_invalid: 'Token is invalid',
  token_expired: 'Token is expired',
  token_revoked: 'Token is blacklisted',
  logout_token_invalid: 'The refresh token is invalid, expired, or already blacklisted.',
  logout_token_not_yours: 'This refresh token does not belong to the current user.',
  workers_only: 'Only workers can perform this action.',
  employers_only: 'Only employers can perform this action.',
  verified_employers_only: 'Only verified employers can perform this action.',
  phone_digits: 'Phone number must contain exactly 10 digits.',
  email_taken: 'An account already uses this email address.',
  phone_taken: 'user with this phone number already exists.',
  name_characters: 'Name can only contain letters, spaces, hyphens, apostrophes and full stops.',
  name_too_long: 'Name must be {{max_length}} characters or fewer.',
  password_too_short: 'This password is too short. It must contain at least {{min_length}} characters.',
  password_too_common: 'This password is too common.',
  password_entirely_numeric: 'This password is entirely numeric.',
  worker_profile_not_found: 'Worker profile not found.',
  worker_profile_required: 'Worker profile not found. Create your worker profile first.',
  worker_profile_not_created: 'Worker profile not found. Submit a POST request to create one.',
  worker_profile_exists: 'Worker profile already exists.',
  worker_profile_has_history: 'Worker profile cannot be deleted while application history exists.',
  employer_profile_not_found: 'Employer profile not found.',
  employer_profile_not_created: 'Employer profile not found. Submit a POST request to create one.',
  employer_profile_exists: 'Employer profile already exists.',
  employer_profile_has_history: 'Employer profile cannot be deleted while job history exists.',
  pan_vat_digits: 'PAN/VAT number must be exactly 9 digits.',
  pan_vat_taken: 'This PAN/VAT number is already registered.',
  pan_vat_exists: 'employer profile with this pan vat number already exists.',
  coordinates_incomplete: 'Latitude and longitude must be provided together.',
  commute_consent_outdated:
    'The notice about commute routing has changed. Read the current one and try again.',
  commute_consent_location_changed:
    'Your saved location has changed. Check it again before you agree.',
  commute_consent_notice:
    'If you agree, we send approximate locations of your saved home and workplaces to Geoapify, an outside company, to estimate road distances and travel times.\n\nBefore sending your home location, we reduce its precision to about 100 metres. It can still reveal roughly where you live.\n\nYou can withdraw your permission at any time. Your saved location stays in your profile, but information already sent cannot be taken back.\n\nEmployers do not see your home location, distance, travel time or whether you agreed.\n\nYou can still receive job suggestions without agreeing. These suggestions will not include a verified road distance from your home.',
  commute_confirmation_notice:
    'If you can travel to this workplace, you can tell the employer. It is your choice and is not required to apply. Confirming does not guarantee a job. The employer sees whether you confirmed for this job. They do not see where you live, your distance or how you travel. Your confirmation ends if the workplace or employer changes, and you can withdraw it at any time. This is separate from permission to send locations to Geoapify.',
  commute_confirm_action:
    'I can travel to this workplace',
  commute_withdraw_action:
    'Withdraw my confirmation',
  commute_confirmation_active:
    'You have confirmed that you can travel to this workplace. The employer can see this.',
  commute_confirmation_none:
    'You have not confirmed that you can travel to this workplace.',
  commute_confirmation_workplace_changed:
    'The workplace or the employer of this job has changed, so your confirmation has ended. Look at the job again and confirm again if you can travel there.',
  commute_confirmation_place_changed:
    'The workplace or the employer has just changed. Look at the job again before you confirm.',
  commute_confirmation_job_closed:
    "You can't confirm your travel for this job now.",
  commute_confirmed:
    'The worker has confirmed that they can travel to this workplace.',
  commute_not_confirmed:
    'Travel to this workplace is not confirmed. This does not mean the worker is unable to travel there.',
  cv_language_unsupported: 'Choose English or Nepali for the CV.',
  cv_pdf_nepali_unavailable:
    "The CV can't be downloaded in Nepali right now. You can still view it on this page, or download it in English.",
  cv_pdf_unavailable:
    "Your CV has Nepali or other special characters that PDF download can't show right now. You can still view your CV on this page.",
  photo_busy: 'Photos are busy right now. Try again in a few seconds.',
  photo_invalid: 'The uploaded file is not a valid image.',
  photo_type: 'Upload a JPG, PNG, or WebP image.',
  photo_type_mismatch: 'The image contents do not match the declared file type.',
  photo_name_mismatch: 'The image contents do not match the filename extension.',
  photo_file_too_large: 'Profile photo must be 2 MB or smaller.',
  photo_dimensions: 'Profile photo dimensions must not exceed 4096 px or 16 megapixels.',
  photo_progressive_too_large:
    'Progressive JPG photos of this type must not exceed {{megapixels}} megapixels. Upload a smaller photo, or save it as a standard JPG.',
  photo_webp_too_large:
    'WebP photos must not exceed {{megapixels}} megapixels. Upload a smaller photo, or a JPG.',
  photo_animated: 'Animated images are not supported. Upload a still photo.',
  skill_needs_letter: 'Enter a skill containing at least one letter.',
  skill_too_long: 'The normalized skill exceeds 150 characters.',
  too_many_skills: 'Select no more than 500 unique skill IDs.',
  skills_not_available: 'Select valid active skill IDs. Invalid IDs: [{{skill_ids}}].',
  analysis_text_too_long: 'Enter no more than {{max_length}} characters.',
  analysis_not_confirmed:
    'Confirm that the preview contains no names, contact details, exact addresses, employer identities, or confidential information.',
  analysis_personal_details:
    'Remove contact details, links, and exact address information before AI processing.',
  search_too_long: 'Enter no more than 150 characters.',
  filter_id_invalid: 'Must be a positive 64-bit integer.',
  job_not_found: 'Job not found.',
  job_deadline_after_start: 'Application deadline must be earlier than the scheduled start.',
  job_deadline_past: 'Application deadline cannot be in the past.',
  job_subcategory_mismatch: 'This subcategory does not belong to the selected category.',
  job_skills_outside_subcategory:
    'Every job skill must belong to the selected subcategory. Invalid skill(s): {{skills}}.',
  job_skills_need_replacing:
    'Supply a replacement skill list when changing the subcategory because existing skills belong elsewhere.',
  job_skills_in_both_lists:
    'A skill cannot be both required and preferred: {{skills}}. Remove it from one list.',
  job_reopen_not_allowed: 'A closed job cannot be reopened.',
  job_update_owner_only: 'Only the owning employer can update this job.',
  job_delete_owner_only: 'Only the owning employer can delete this job.',
  job_has_history: 'Job cannot be deleted while application history exists. Close the job instead.',
  job_applications_owner_only: 'Only the owning employer can view applications for this job.',
  job_candidates_owner_only: 'Only the owning employer can view candidates for this job.',
  job_recommendations_owner_only: 'Only the owning employer can view recommendations for this job.',
  query_not_number: '{{name}} must be a number.',
  query_not_finite: '{{name}} must be a finite number.',
  query_not_integer: '{{name}} must be an integer.',
  query_too_small: '{{name}} must be at least {{min_value}}.',
  query_too_large: '{{name}} must be at most {{max_value}}.',
  query_out_of_range: '{{name}} must be between {{min_value}} and {{max_value}}.',
  query_not_a_choice: '{{name}} is not a valid choice.',
  query_not_supported: '{{name}} is not supported here.',
  query_coordinates_incomplete: 'latitude and longitude must be supplied together.',
  query_distance_needs_location:
    'max_distance_km requires latitude and longitude query parameters or a worker profile with both coordinates.',
  query_distance_needs_profile:
    'max_distance_km needs a worker account with a profile. To search from another place, enter the place in the job search.',
  road_browse_off:
    'Searching by road distance is not available now.',
  road_browse_notice:
    "When you press Search, we may send an approximate starting location to Geoapify, an outside company, to find jobs by road distance.\n\nWe reduce the location's precision to about 1 kilometre. It can still reveal roughly where you are.\n\nYour permission is for this search only. We do not save the starting location as a raw coordinate or change your profile. You can also browse jobs without sharing a starting location.",
  commute_state_verified:
    'The distance by road is known.',
  commute_state_no_route:
    'The map has no route for this way of travelling. There may still be one.',
  commute_state_imprecise:
    'The place is too far from a road on the map, so the distance is not known.',
  commute_state_snap_unknown:
    'It is not clear which road leads to this place, so the distance is not known.',
  commute_state_too_far:
    'This place is too far away to work out the distance by road.',
  commute_state_no_consent:
    'You have not allowed Geoapify to work out distances. You can allow it in your profile.',
  commute_state_no_location:
    'Add your location to your profile to see distances.',
  commute_state_mode_unspecified:
    'Choose how you travel to see distances.',
  commute_state_mode_unsupported:
    'Distances cannot be worked out for public transport.',
  commute_state_budget_exhausted:
    'The limit for working out road distances has been reached. Try again later, or browse jobs without distances.',
  commute_state_temporarily_unavailable:
    'The distance could not be worked out just now. Try again later.',
  commute_state_not_checked:
    'The distance has not been worked out yet.',
  commute_state_not_calculated:
    'The distance is not worked out for jobs you have applied to, or while you are not available for work.',
  commute_state_visitor_limit:
    'Too many searches by distance. Wait a little, or look at jobs without distances.',
  commute_ranking_complete:
    'All jobs whose distance could make a difference were checked.',
  commute_ranking_limited:
    'Only some jobs were checked. There may be others that suit you better.',
  commute_ranking_interrupted:
    'Not all distances could be worked out. There may be others that suit you better.',
  commute_ranking_without_commute:
    'These jobs are shown without distances.',
  application_not_found: 'Application not found.',
  application_gone: 'Application no longer exists.',
  application_not_participant: 'You are not a participant in this application.',
  application_job_closed: 'This job is not currently accepting applications.',
  application_deadline_passed: 'The application deadline for this job has passed.',
  application_duplicate: 'You have already applied to this job.',
  application_transition_not_allowed: 'Cannot transition application from {{from_status}} to {{to_status}}.',
  rating_not_completed: 'Only completed applications can be rated.',
  rating_duplicate: 'You have already rated this application.',
  match_required_skills: 'Matches {{matched}} of {{total}} required skills.',
  match_missing_required_skills: 'Missing required skill(s): {{skills}}.',
  match_preferred_skills: 'Also matches {{matched}} preferred skills.',
  match_distance: 'Located {{distance_km}} km from the job.',
  match_distance_unknown: 'Worker location is unavailable; distance could not be calculated.',
  match_experience_met: 'Meets the required experience.',
  match_experience_short:
    'Worker has less experience ({{worker_years}} yr) than required ({{required_years}} yr).',
  match_worker_available: 'Available for work.',
  match_wage_met: "Job wage meets the worker's expected wage.",
  match_wage_below: "Offered wage is below the worker's expected wage.",
  match_outside_travel_radius: 'Worker is outside the preferred travel radius.',
  match_employer_verified: 'Employer profile is verified.',
  match_worker_contact_verified: "Worker's contact is verified.",
  match_employer_completed_jobs_one: 'Employer has completed {{count}} job through Karmasheel.',
  match_employer_completed_jobs_other: 'Employer has completed {{count}} jobs through Karmasheel.',
  match_worker_completed_jobs_one: 'Worker has completed {{count}} job through Karmasheel.',
  match_worker_completed_jobs_other: 'Worker has completed {{count}} jobs through Karmasheel.',
  match_employer_rating_one: 'Employer has an average rating of {{average}}/5 from {{count}} rating.',
  match_employer_rating_other: 'Employer has an average rating of {{average}}/5 from {{count}} ratings.',
  match_worker_rating_one: 'Worker has an average rating of {{average}}/5 from {{count}} rating.',
  match_worker_rating_other: 'Worker has an average rating of {{average}}/5 from {{count}} ratings.',
  advisory_learn_skill_one:
    'Learning {{skill}} could strengthen your match for {{count}} near-miss job that requires it.',
  advisory_learn_skill_other:
    'Learning {{skill}} could strengthen your match for {{count}} near-miss jobs that require it.',
  advisory_learn_skill_checked_one:
    'Among the jobs checked, learning {{skill}} could strengthen your match for {{count}} near-miss job that requires it.',
  advisory_learn_skill_checked_other:
    'Among the jobs checked, learning {{skill}} could strengthen your match for {{count}} near-miss jobs that require it.',
} as const

/** Application statuses inside those messages. */
export const serverStatus = {
  APPLIED: 'APPLIED',
  SHORTLISTED: 'SHORTLISTED',
  CONTACTED: 'CONTACTED',
  HIRED: 'HIRED',
  COMPLETED: 'COMPLETED',
  REJECTED: 'REJECTED',
  WITHDRAWN: 'WITHDRAWN',
  CANCELLED: 'CANCELLED',
} as const
