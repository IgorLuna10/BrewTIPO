export const MIN_PASSWORD_LENGTH = 12;
export const MAX_PASSWORD_LENGTH = 128;

export function evaluatePassword(password = "") {
  const value = String(password || "");
  const minLength = value.length >= MIN_PASSWORD_LENGTH;
  const maxLength = value.length <= MAX_PASSWORD_LENGTH;
  const hasUpper = /[A-Z]/.test(value);
  const hasLower = /[a-z]/.test(value);
  const hasDigit = /\d/.test(value);
  const hasSpecial = /[^A-Za-z0-9\s]/.test(value);

  const rules = [
    { id: "length", label: `At least ${MIN_PASSWORD_LENGTH} characters`, met: minLength },
    { id: "upper", label: "One uppercase letter (A-Z)", met: hasUpper },
    { id: "lower", label: "One lowercase letter (a-z)", met: hasLower },
    { id: "digit", label: "One number (0-9)", met: hasDigit },
    { id: "special", label: "One special character (!@#$...)", met: hasSpecial },
  ];

  return {
    minLength,
    maxLength,
    hasUpper,
    hasLower,
    hasDigit,
    hasSpecial,
    isValid: minLength && maxLength && hasUpper && hasLower && hasDigit && hasSpecial,
    rules,
  };
}
