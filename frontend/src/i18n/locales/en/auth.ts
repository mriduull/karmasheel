export const auth = {
  phoneNumber: 'Phone number',
  password: 'Password',
  login: {
    title: 'Log In',
    identifierHint: 'Existing accounts can also use their username.',
    submit: 'Log In',
    newHere: 'New here?',
    registerLink: 'Register',
    invalidCredentials: "That phone number or password isn't right. Please try again.",
  },
  register: {
    title: 'Register',
    roleLabel: 'I am a',
    fullName: 'Full name',
    email: 'Email',
    emailHint: 'Optional',
    phoneHint: "We'll use this to reach you — required",
    submit: 'Create account',
    haveAccount: 'Already have an account?',
    loginLink: 'Log In',
    createdTitle: 'Account created',
    createdBody:
      'Welcome, <name>{{name}}</name> — your account is ready. Log in to set up your profile next.',
    continueToLogin: 'Continue to Log In',
  },
} as const

/** Form checks made in the browser (src/validation/auth.ts). */
export const validation = {
  phoneRequired: 'Phone number is required.',
  phoneDigits: 'Phone number must contain exactly 10 digits.',
  passwordRequired: 'Password is required.',
  passwordTooShort: 'Must be at least 8 characters.',
  fullNameRequired: 'Full name is required.',
  fullNameTooLong: 'Must be at most 150 characters.',
  fullNameCharacters: 'Name can only contain letters, spaces, hyphens, apostrophes and full stops.',
  emailInvalid: 'Enter a valid email address.',
} as const

/** Exact sentences the login and registration API sends. They are matched by
 * this text (src/i18n/messages.ts), so do not reword them. */
export const server = {
  phoneTaken: 'user with this phone number already exists.',
  phoneDigits: 'Phone number must contain exactly 10 digits.',
  nameCharacters: 'Name can only contain letters, spaces, hyphens, apostrophes and full stops.',
  nameTooLong: 'Name must be 150 characters or fewer.',
  emailInvalid: 'Enter a valid email address.',
  fieldRequired: 'This field is required.',
  fieldBlank: 'This field may not be blank.',
  passwordTooShort: 'This password is too short. It must contain at least 8 characters.',
  passwordTooCommon: 'This password is too common.',
  passwordNumeric: 'This password is entirely numeric.',
  passwordLikeUsername: 'The password is too similar to the username.',
  passwordLikeEmail: 'The password is too similar to the email address.',
  passwordLikeName: 'The password is too similar to the first name.',
} as const
