// The Microsoft sign-in window, for the two separate logins of Finch. It starts as a page of ours that
// says which login it is for, so the code is copied there and not in the main window. Microsoft wants
// it entered by hand: that stops anyone from having their own login approved by you.
export const PURPOSES = {
  taking: { title: 'Data taking login', color: '#e0a100', text: 'For taking data at the beamline. It does not let you read data in Analysis.' },
  reading: { title: 'Data reading login', color: '#2574b3', text: 'For reading your data in Analysis. It does not let anyone take data.' },
};

// Only a click in the window itself may copy. Without a clipboard, as over plain http, the older way.
export async function copy(page, code) {
  try {
    await page.navigator.clipboard.writeText(code);
  } catch {
    const box = page.document.createElement('textarea');
    box.value = code;
    page.document.body.append(box);
    box.select();
    const copied = page.document.execCommand('copy');
    box.remove();
    return copied;
  }
  return true;
}

function fill(page, { title, color, text }, challenge) {
  const { document } = page;
  document.title = title;
  const add = (tag, words, style = {}) => {
    const element = document.createElement(tag);
    element.textContent = words;
    Object.assign(element.style, style);
    document.body.append(element);
    return element;
  };
  document.body.replaceChildren();
  Object.assign(document.body.style, { font: '17px Roboto, Arial, sans-serif', color: '#263b45', margin: 0, padding: '0 2rem', textAlign: 'center', borderTop: `.7rem solid ${color}` });
  add('h1', title, { fontSize: '1.5rem', margin: '1.5rem 0 .3rem' });
  add('p', text, { marginTop: 0 });
  if (!challenge) return add('p', 'Asking Microsoft for a code…');
  add('p', challenge.code, { font: 'bold 2.4rem monospace', letterSpacing: '.12em', userSelect: 'all', margin: '1.5rem' });
  const go = add('button', 'Copy code and continue', { font: 'inherit', padding: '.7rem 1.2rem', background: '#105c78', color: 'white', border: 0, cursor: 'pointer' });
  go.onclick = async () => {
    if (!(await copy(page, challenge.code)) && !page.confirm(`The code could not be copied. Note it first: ${challenge.code}`)) return;
    page.opener = null;
    page.location = challenge.url;
  };
  add('p', 'On the Microsoft page, paste it with Ctrl+V. Then check the name before you sign in: the browser may remember someone else.');
  go.focus();
}

// Outside any component, because a drop-down may close and open again while someone signs in.
export function signInWindow(purpose) {
  let page = null, code = null;
  return {
    // By the click itself, or the browser would block it; the code follows.
    open() {
      page?.close();
      code = null;
      page = window.open('about:blank', '_blank', 'popup,width=560,height=720');
      if (page) fill(page, PURPOSES[purpose]);
    },
    show(challenge) {
      if (!page || code === challenge.code) return; // it may already be at Microsoft
      code = challenge.code;
      if (!page.closed) fill(page, PURPOSES[purpose], challenge);
    },
    close() {
      page?.close();
      page = code = null;
    },
  };
}
