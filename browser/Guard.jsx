import React from 'react';

// What people half filled in and the browser keeps. Forgetting it is the way out when it breaks a page.
const KEPT = /^smi\.(custom\.|measure|iq|marked|back)/;

// One broken page must not take the window with it: the status bar, the queue and the other pages stay.
export default class Guard extends React.Component {
  state = { error: null };

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidUpdate(before) {
    if (this.state.error && before.name !== this.props.name) this.setState({ error: null });
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const forget = () => {
      for (const store of [localStorage, sessionStorage]) Object.keys(store).filter((k) => KEPT.test(k)).forEach((k) => store.removeItem(k));
      window.location.reload();
    };
    return <section className="broken-page" role="alert">
      <h2>This page has a problem</h2>
      <p>Nothing at the beamline was changed by it. The queue goes on, and the other pages still work.</p>
      <div className="actions"><button className="primary" onClick={() => this.setState({ error: null })}>Try again</button>
        <button onClick={forget}>Start this page fresh (forgets what was half filled in)</button></div>
      <small>For beamline staff: {String(error?.message || error).slice(0, 300)}</small>
    </section>;
  }
}
