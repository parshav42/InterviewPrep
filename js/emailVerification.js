const WIDTH = 6;

export function emailCodeMarkup() {
  const digits = Array.from({ length: WIDTH }, (_, index) => `<input data-email-digit type="text" inputmode="numeric"
    autocomplete="${index === 0 ? 'one-time-code' : 'off'}" aria-label="Digit ${index + 1} of ${WIDTH}"
    pattern="[0-9]" maxlength="${index === 0 ? WIDTH : 1}" required>`).join('');
  return `<fieldset class="field email-code">
    <legend>Verification code</legend>
    <div class="email-digits">${digits}</div>
    <p class="subtle email-code-time" id="email-code-time"></p>
  </fieldset>`;
}

export function bindEmailCodeDigits(form) {
  const boxes = [...form.querySelectorAll('[data-email-digit]')];
  const focusDigit = index => {
    boxes[index].focus();
    boxes[index].select();
  };

  function writeDigits(index, value) {
    const digits = value.replace(/[^0-9]/g, '');
    if (!digits) {
      boxes[index].value = '';
      return;
    }
    const start = digits.length >= WIDTH ? 0 : index;
    const filled = digits.slice(0, WIDTH - start);
    [...filled].forEach((digit, offset) => { boxes[start + offset].value = digit; });
    focusDigit(Math.min(start + filled.length, WIDTH - 1));
  }

  boxes.forEach((box, index) => {
    box.addEventListener('focus', () => box.select());
    box.addEventListener('input', () => writeDigits(index, box.value));
    box.addEventListener('paste', event => {
      event.preventDefault();
      writeDigits(index, event.clipboardData.getData('text'));
    });
    box.addEventListener('keydown', event => {
      if (event.key === 'Backspace' && !box.value && index > 0) {
        event.preventDefault();
        boxes[index - 1].value = '';
        focusDigit(index - 1);
      } else if (event.key === 'ArrowLeft' && index > 0) {
        event.preventDefault();
        focusDigit(index - 1);
      } else if (event.key === 'ArrowRight' && index < WIDTH - 1) {
        event.preventDefault();
        focusDigit(index + 1);
      }
    });
  });
  return boxes;
}
