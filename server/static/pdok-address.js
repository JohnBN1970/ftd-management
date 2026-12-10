/* Reusable, explicit-selection PDOK address lookup. No third-party browser requests. */
(function () {
  'use strict';
  function attach(parent, fields, api, isCurrent) {
    const make = (tag, text, target) => {
      const n = document.createElement(tag);
      if (text) n.textContent = text;
      target.append(n);
      return n;
    };
    const panel = make('div', '', parent);
    panel.className = 'pdok-address';
    parent.insertBefore(panel, fields.address.parentElement);
    const label = make('label', 'Adres zoeken via PDOK', panel);
    const input = make('input', '', label);
    input.type = 'search';
    input.placeholder = 'Postcode en huisnummer of straat en plaats';
    input.maxLength = 120;
    input.autocomplete = 'off';
    const status = make('p', '', panel);
    status.className = 'pdok-address-status';
    status.setAttribute('role', 'status');
    const results = make('div', '', panel);
    results.className = 'pdok-address-results';
    let timer, sequence = 0;
    function reset() {
      clearTimeout(timer);
      sequence++;
      input.value = '';
      status.textContent = '';
      results.replaceChildren();
    }
    const current = id => id === sequence && panel.isConnected && isCurrent();
    async function lookup(id, query) {
      if (!current(id)) return;
      status.textContent = 'Adressen zoeken…';
      try {
        const response = await api('/customers/address-search?q=' + encodeURIComponent(query));
        if (!current(id)) return;
        results.replaceChildren();
        status.textContent = response.results.length ? 'Selecteer het juiste adres.' : 'Geen adres gevonden. Probeer een andere zoekterm of vul het adres handmatig in.';
        for (const address of response.results) {
          const choice = make('button', address.label, results);
          choice.type = 'button';
          choice.onclick = () => {
            if (!current(id)) return;
            for (const key of ['address', 'postcode', 'city', 'country']) {
              if (fields[key]) fields[key].value = address[key];
            }
            reset();
            status.textContent = 'Adres overgenomen. Controleer en sla de klant op.';
            fields.address.focus();
          };
        }
      } catch (error) {
        if (current(id)) status.textContent = error.message + ' Handmatige invoer blijft mogelijk.';
      }
    }
    function schedule(immediate) {
      clearTimeout(timer);
      const id = ++sequence;
      results.replaceChildren();
      status.textContent = '';
      const q = input.value.trim();
      if (q.length < 3) return;
      if (immediate) lookup(id, q);
      else timer = setTimeout(() => lookup(id, q), 450);
    }
    input.addEventListener('input', () => schedule(false));
    input.addEventListener('keydown', event => {
      if (event.key === 'Enter') { event.preventDefault(); schedule(true); }
      if (event.key === 'Escape') { event.preventDefault(); reset(); }
    });
    return {reset};
  }
  window.FTDPdok = {attach};
}());
