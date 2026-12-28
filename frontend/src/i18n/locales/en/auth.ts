export const auth = {
  phoneNumber: 'Phone number',
  password: 'Password',
  showPassword: 'Show password',
  hidePassword: 'Hide password',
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
      'Welcome, <name><value/></name> — your account is ready. Log in to set up your profile next.',
    continueToLogin: 'Continue to Log In',
  },
} as const
