'use strict';

const byId = id => document.getElementById(id);
const escapeHtml = s => String(s ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
const usd = amount => '$' + amount.toFixed(2);
const params = new URLSearchParams(location.hash.slice(1));
const invite = params.get('invite');
const hostToken = params.get('host');
const section = params.get('section') || (invite?'guest':hostToken?'events':'shop');
const storageKey = 'gift-together-guest:' + invite;
let token = hostToken || (invite && localStorage.getItem(storageKey)) || '';
let current, editing, results, lastQuery;
let queryId = 0;
const occasions = ['birthday','holiday','anniversary','graduation','housewarming','wedding','thank you','just because'];
const styles = ['curious hobbyist','everyday upgrader','better together'];
const states = 'AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VA VT WA WI WV WY'.split(' ');
const option = (x,selected) => '<option' + (x === selected ? ' selected' : '') + '>' + escapeHtml(x) + '</option>';
const label = (title,name,value,max=80,required=false) => '<label>' + title + '<input name="' + name +
  '" value="' + escapeHtml(value) + '" maxlength="' + max + '"' + (required ? ' required' : '') + '></label>';

function notice(message='') { byId('notice').textContent = message; }
async function api(path,data) {
  const headers = {Accept:'application/json'};
  if (token) headers.Authorization = 'Bearer ' + token;
  if (data) headers['Content-Type'] = 'application/json';
  const response = await fetch('/api/' + path,{headers,method:data?'POST':'GET',body:data?JSON.stringify(data):undefined});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}
function eventLink(kind,key) {
  const url = new URL('/',location.origin);
  url.hash = new URLSearchParams({[kind]:key}).toString();
  return url.href;
}
function sectionLink(destination) {
  const next = new URLSearchParams();
  next.set('section',destination);
  if (hostToken && destination!=='guest') next.set('host',hostToken);
  if (invite && destination!=='events') next.set('invite',invite);
  return '#' + next.toString();
}
function navigation() {
  for (const destination of ['shop','events','guest','wishlist','cart']) {
    const link = byId('nav-' + destination);
    link.href = sectionLink(destination);
    if (destination === section || (destination==='events' && section==='host')) link.setAttribute('aria-current','page');
  }
  updateCartCount();
}
function hero(event) {
  byId('hero-title').textContent = event.title;
  byId('hero-note').textContent = event.note;
  byId('occasion').textContent = event.occasion;
  byId('host-line').textContent = 'For ' + event.host + (event.date ? ' · ' + event.date : '') + (event.style ? ' · ' + event.style : '');
}

function eventsHome() {
  const hosted=deviceData(HOST_EVENTS_KEY,[]);
  byId('page').innerHTML='<section class="stack"><h2>Gift Together events</h2><div class="role-grid">' +
    '<article class="panel stack"><h3>Host an event</h3><p class="muted">Set a date, add a recipient profile, and give guests a few clues to shop from.</p><div><a class="button" href="#section=host">Create an event</a></div></article>' +
    '<article class="panel stack"><h3>Join as a guest</h3><p class="muted">Find your event, see what’s already covered, and choose your gift.</p><div><a class="button" href="#section=guest">Find an event</a></div></article></div>' +
    (hosted.length?'<section class="panel stack"><h3>Events you host on this device</h3>' + hosted.map(event=>'<div><a href="' +
    escapeHtml(eventLink('host',event.key)) + '">' + escapeHtml(event.title) + '</a></div>').join('') + '</section>':'') + '</section>';
}

const PROFILE_KEY='gift-together-recipient-preferences-v1';
const SHOPPER_KEY='gift-together-shopping-preferences-v1';
const HOST_EVENTS_KEY='gift-together-host-events-v1';
const PROFILE_FIELDS=['host','interests','style'];
function deviceData(key,fallback) {
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback; }
  catch { return fallback; }
}
function rememberHost(key,title) {
  const events=deviceData(HOST_EVENTS_KEY,[]).filter(event=>event.key!==key);
  localStorage.setItem(HOST_EVENTS_KEY,JSON.stringify([{key,title},...events].slice(0,25)));
}
function profileActions(form) {
  byId('save-profile').onclick=()=>{
    const data=new FormData(form);
    localStorage.setItem(PROFILE_KEY,JSON.stringify(Object.fromEntries(PROFILE_FIELDS.map(key=>[key,data.get(key)]))));
    notice('Recipient preferences saved on this device.');
  };
  byId('load-profile').onclick=()=>{
    const profile=deviceData(PROFILE_KEY,null);
    if (!profile) { notice('No preferences saved on this device.'); return; }
    for (const key of PROFILE_FIELDS) form.elements.namedItem(key).value=profile[key] || '';
    notice('Saved recipient preferences loaded.');
  };
  byId('delete-profile').onclick=()=>{
    localStorage.removeItem(PROFILE_KEY);
    notice('Saved preferences deleted from this device. Saved events still have their own profiles.');
  };
  byId('clear-profile').onclick=()=>{
    for (const key of ['interests','style']) form.elements.namedItem(key).value='';
    notice('Event preferences cleared. Save the event to apply.');
  };
}

function editor(event={},products=[]) {
  editing = {event,products,clues:(event.clues || []).map(clue=>({...clue}))};
  byId('page').innerHTML = '<section class="panel narrow form"><div class="bar spread"><h2>' + (current ? 'Host view · Manage your event' : 'Create a gifting event') + '</h2>' +
    (current ? '<div class="bar"><a class="button minor" href="#section=events">All events</a>' +
    '<a class="button minor" target="_blank" rel="noopener noreferrer" href="' +
    escapeHtml(eventLink('invite',current.invite)) + '">Open Guest view</a></div>' : '<a href="#section=guest">Join as a guest</a>') + '</div>' +
    (current ? '<div class="data-note muted">Event ID <strong>' + escapeHtml(current.id) +
    '</strong><p>Your guests’ gift choices stay hidden in this host view.</p></div><label>Guest invite link<input id="invite-url" readonly value="' +
    escapeHtml(eventLink('invite',current.invite)) + '"></label><div class="bar"><button id="copy-invite" class="minor" type="button">Copy invite link</button></div>' :
    '<p class="muted">Start with an occasion and a few gift clues. Share the guest link when you’re ready.</p><button type="button" class="minor" id="template">Use a coffee birthday template</button>') +
    '<form id="event-form" class="form">' +
    label('Event name','title',event.title,80,true) +
    '<div class="row">' + label('Host name (for event search)','organizer',event.organizer,50) +
    label('Recipient name','host',event.host,50,true) + '</div>' +
    '<label>Event date<input name="date" type="date" value="' + escapeHtml(event.date) + '"></label>' +
    '<div class="row"><label>Occasion<select name="occasion">' + occasions.map(x=>option(x,event.occasion)).join('') +
    '</select></label><label>Gifting personality<select name="style"><option value="">Choose a style (optional)</option>' +
    styles.map(x=>option(x,event.style)).join('') + '</select></label></div>' +
    label('Recipient interests (comma separated)','interests',event.interests,150) +
    '<label>Expected number of guests (optional)<input name="guest_count" id="guest-count" type="number" min="0" max="1000" step="1" value="' + escapeHtml(event.guest_count || '') + '" placeholder="e.g. 5"></label>' +
    '<details class="data-note"><summary>Saved preferences</summary><div class="bar preference-buttons">' +
    '<button type="button" class="minor" id="save-profile">Save on this device</button>' +
    '<button type="button" class="minor" id="load-profile">Use saved preferences</button>' +
    '<button type="button" class="minor" id="delete-profile">Delete saved preferences</button>' +
    '<button type="button" class="minor" id="clear-profile">Clear event preferences</button></div></details>' +
    '<label class="check"><input type="checkbox" name="listed"' + ((event.listed ?? !current)?' checked':'') +
    '> Let guests find this event by name or host</label><p class="detail">Without listing, guests can still join using the event ID or invite link.</p>' +
    '<label>Note for guests<textarea name="note" maxlength="320">' + escapeHtml(event.note) + '</textarea></label>' +
    '<section class="exact-picker stack"><h3>Exact gift selection</h3><p class="muted">Build a wishlist before sharing the event. Choose more gifts than invited guests so everyone has options.</p>' +
    '<label>Search products by name or keyword<input type="search" id="exact-search" placeholder="e.g. coffee, yoga, headphones" autocomplete="off" maxlength="100"></label>' +
    '<label class="check"><input type="checkbox" id="exact-archive"> Include historical gift ideas</label>' +
    '<div id="exact-results" class="stack" aria-live="polite"></div><div id="exact-count" class="data-note" role="status"></div><div id="exact-selected" class="stack"></div></section>' +
    '<h3>Gift clues</h3><p class="muted">Give guests a theme to explore, or add exact recommendations to the wishlist above.</p>' +
    '<div class="bar"><label>Suggestion budget ($)<input name="clue_budget" type="number" min="1" max="10000" value="40"></label>' +
    '<button type="button" class="minor" id="generate-clues">Suggest gift clues</button></div><div id="suggested-clues" class="stack" aria-live="polite"></div>' +
    '<div id="edit-clues" class="stack"></div><div class="bar"><button type="button" class="minor" id="add-clue">Add a clue</button>' +
    '<button>' + (current ? 'Save event' : 'Create event') + '</button></div></form></section>';
  byId('add-clue').onclick = ()=>{
    if (editing.clues.length >= 60) { notice('Each event can have up to 60 gifts and clues.'); return; }
    editing.clues.push({hint:'',interests:'',product_id:''});
    renderClues();
    byId('edit-clues').lastElementChild?.querySelector('input')?.focus();
  };
  const eventForm=byId('event-form');
  profileActions(eventForm);
  byId('exact-search').oninput=renderExactSearch;
  byId('exact-archive').onchange=renderExactSearch;
  byId('exact-search').onkeydown=e=>{if(e.key==='Enter') e.preventDefault();};
  byId('guest-count').oninput=renderExactCount;
  byId('generate-clues').onclick=()=>generateClues(eventForm);
  eventForm.onsubmit = async e=>{
    e.preventDefault();
    const form = e.currentTarget, submit = form.querySelector('button:not([type])');
    submit.disabled = true;
    const values=new FormData(form);
    const data = {...Object.fromEntries(values),listed:values.has('listed'),clues:editing.clues};
    try {
      if (current) {
        current = await api('edit',data);
        if (hostToken) rememberHost(hostToken,current.event.title);
        hero(current.event);
        notice('Event saved.');
      } else {
        const created = await api('create',data);
        rememberHost(created.token,data.title);
        location.href = eventLink('host',created.token);
      }
    } catch (error) { notice(error.message); }
    finally { submit.disabled = false; }
  };
  if (byId('copy-invite')) byId('copy-invite').onclick=async()=>{
    const field=byId('invite-url');
    try { await navigator.clipboard.writeText(field.value); notice('Guest link copied. Keep your host link private.'); }
    catch { field.select(); notice('Guest link selected for copying.'); }
  };
  if (byId('template')) byId('template').onclick=()=>editor({
    title:'Slow Sunday Mornings',host:'Maya',organizer:'Maya',occasion:'birthday',style:'curious hobbyist',interests:'coffee, brunch',
    note:'Coffee, cake, and time with friends. Here are a few things I’d enjoy.',
    clues:[{hint:'A coffee I probably haven’t tried',interests:'coffee, tasting'},
      {hint:'Something we can use at brunch',interests:'coffee, brunch'}]
  },products);
  renderClues();
}

async function generateClues(form) {
  if (!form.reportValidity()) return;
  const target=byId('suggested-clues');
  const button=byId('generate-clues');
  button.disabled=true;
  target.textContent='Finding ideas for this event…';
  try {
    const ideas=await api('clues',Object.fromEntries(new FormData(form)));
    target.innerHTML=ideas.length ? ideas.map((idea,i)=>'<article class="clue-editor stack"><strong>' + escapeHtml(idea.hint) +
      '</strong><p class="detail">' + escapeHtml(idea.title) + (idea.popularity_score===null?'':' · Category popularity ' + Math.round(idea.popularity_score*100) + '/100') +
      '</p><div class="bar"><button type="button" class="minor" data-hint="' + i + '">Use as a clue</button>' +
      '<button type="button" class="minor" data-exact="' + i + '">Add exact gift</button></div></article>').join('') :
      '<p class="muted">No matching ideas. Try a broader interest or a higher budget.</p>';
    target.onclick=e=>{
      const action=e.target.closest('[data-hint],[data-exact]');
      if (!action) return;
      if (editing.clues.length>=60) { notice('Each event can have up to 60 gifts and clues.'); return; }
      const idea=ideas[Number(action.dataset.hint ?? action.dataset.exact)];
      const exact=action.dataset.exact!==undefined;
      if (exact) { addExact({id:idea.product_id,title:idea.title},idea.interests); return; }
      editing.clues.push({hint:idea.hint.slice(0,120), interests:idea.interests, product_id:''});
      renderClues();
      notice('Clue added. You can edit it before saving.');
    };
  } catch(error) { target.textContent=error.message; }
  finally { button.disabled=false; }
}
function addExact(product,interests='') {
  if (editing.clues.some(clue=>clue.product_id===product.id)) { notice('This exact gift is already selected.'); return; }
  if (editing.clues.length>=60) { notice('Each event can have up to 60 gifts and clues.'); return; }
  editing.clues.push({hint:product.title.slice(0,120),interests,product_id:product.id});
  renderClues();
  notice('Exact gift added to your wishlist.');
}
function renderExactCount() {
  const count=editing.clues.filter(clue=>clue.product_id).length;
  const guests=Number(byId('guest-count').value)||0;
  byId('exact-count').textContent=count + ' exact gift' + (count===1?'':'s') + ' selected' +
    (guests ? ' · ' + guests + ' expected guest' + (guests===1?'':'s') + '. ' +
      (count>guests ? 'Great! Guests have extra options.' : 'Try adding at least ' + (guests+1-count) + ' more for flexibility.') :
      '. Add your expected guest count to see how many extra options to choose.');
}
function listingShort(p) {
  if (p && walmartBroken(p.id)) return 'Not available on Walmart';
  return ({found:'Walmart listing found',unavailable:'Not available on Walmart',unverified:'Walmart listing unverified'})[p?.walmart_listing_status] || 'Other retailer';
}
function renderExactSearch() {
  const target=byId('exact-results');
  const words=byId('exact-search').value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) { target.innerHTML='<p class="detail">Type a product name or keyword to search the catalog.</p>'; return; }
  const chosen=new Set(editing.clues.map(c=>c.product_id));
  const matches=editing.products.filter(p=>(byId('exact-archive').checked || (p.walmart_listing_status==='found' && !walmartBroken(p.id))) && words.every(w=>[p.title,p.category,p.keywords,p.id].join(' ').toLowerCase().includes(w)));
  target.innerHTML=matches.length ? '<p class="detail">' + matches.length + ' matches' + (matches.length>12?' · Showing first 12; refine your search':'') + '</p>' +
    matches.slice(0,12).map(p=>'<article class="exact-result bar spread"><div><strong>' + escapeHtml(p.title) +
      '</strong><p class="detail">' + escapeHtml(p.category || 'Other gifts') + ' · ' + usd(p.price) + ' reference price · ' + escapeHtml(listingShort(p)) + '</p></div><button type="button" class="minor" data-add-exact="' +
      escapeHtml(p.id) + '"' + (chosen.has(p.id)?' disabled':'') + '>' + (chosen.has(p.id)?'Selected':'Add gift') + '</button></article>').join('') :
    '<p class="detail">No matching current gifts. Try another keyword or include historical gift ideas.</p>';
  target.onclick=e=>{
    const btn=e.target.closest('[data-add-exact]');
    if (btn) { const p=editing.products.find(p=>p.id===btn.dataset.addExact); if(p) addExact(p); }
  };
}
function renderClues() {
  const target = byId('edit-clues');
  const selected=byId('exact-selected');
  selected.innerHTML=editing.clues.map((clue,i)=>({clue,i})).filter(x=>x.clue.product_id).map(({clue,i})=>{
    const product=editing.products.find(p=>p.id===clue.product_id);
    return '<article class="exact-result bar spread"><div><strong>' + escapeHtml(product?.title || clue.hint) +
      '</strong><p class="detail">' + (product ? escapeHtml(product.category || 'Other gifts') + ' · ' + usd(product.price) + ' reference price · ' + escapeHtml(listingShort(product)) : 'Previously selected listing') +
      '</p></div><button type="button" class="minor" data-remove="' + i + '">Remove</button></article>';
  }).join('') || '<p class="detail">No exact gifts selected yet.</p>';
  target.innerHTML = editing.clues.map((clue,i)=>({clue,i})).filter(x=>!x.clue.product_id).map(({clue,i})=>'<div class="clue-editor form" data-index="' + i + '">' +
    label('Gift clue','hint',clue.hint,120) + label('Clue interests (optional)','interests',clue.interests,100) +
    '<button type="button" class="minor" data-remove="' + i + '">Remove clue</button></div>').join('');
  target.oninput = e=>{
    const wrapper=e.target.closest('[data-index]');
    if (wrapper && e.target.name) editing.clues[Number(wrapper.dataset.index)][e.target.name]=e.target.value;
  };
  const remove=e=>{
    const btn=e.target.closest('[data-remove]');
    if (!btn) return;
    editing.clues.splice(Number(btn.dataset.remove),1);
    renderClues();
  };
  target.onclick=selected.onclick=remove;
  renderExactCount();
  renderExactSearch();
}
function join() {
  byId('page').innerHTML = '<section class="panel narrow stack"><h2>Guest view</h2>' +
    (invite ? '<p class="muted">Open this event to see its gift clues, recommendations, and gifts already chosen.</p>' :
    '<form id="event-search" class="form">' + label('Search by event ID, event name, or host','query','',100,true) +
    '<div><button>Search events</button></div></form><div id="event-search-results" class="stack" aria-live="polite"></div>') +
    '<form id="join" class="form">' + (invite ? '' : label('Or paste a guest invite link','invite_url','',800,true)) +
    '<div><button' + (invite ? '' : ' class="minor"') + '>Join as guest</button></div></form></section>';
  if (byId('event-search')) byId('event-search').onsubmit=async e=>{
    e.preventDefault();
    const target=byId('event-search-results');
    target.textContent='Searching events…';
    try {
      const matches=await api('events/search',Object.fromEntries(new FormData(e.currentTarget)));
      target.innerHTML=matches.length?matches.map(event=>'<div class="bar spread cart-row"><div><strong>' +
        escapeHtml(event.title) + '</strong><p class="detail">' + escapeHtml(event.host) +
        (event.date?' · '+escapeHtml(event.date):'') + '</p></div><a class="button minor" href="' +
        escapeHtml(eventLink('invite',event.invite)) + '">Open event</a></div>').join('') :
        '<p class="muted">No events matched. Try an event ID or use your invite link.</p>';
    } catch(error) { target.textContent=error.message; }
  };
  byId('join').onsubmit = async e=>{
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    try {
      const entered = invite || new URL(form.get('invite_url'),location.origin).hash;
      const inviteCode = invite || new URLSearchParams(entered.slice(1)).get('invite');
      if (!inviteCode) throw new Error('Paste the guest invite link that the host shared.');
      const result = await api('join',{invite:inviteCode});
      token = result.token;
      localStorage.setItem('gift-together-guest:' + inviteCode,token);
      if (!invite) {
        location.href=eventLink('invite',inviteCode);
        return;
      }
      current = await api('event');
      guestPage();
    } catch (error) { notice(error.message); }
  };
}
function guestPage() {
  hero(current.event);
  byId('page').innerHTML = '<div class="layout"><aside class="panel form"><p class="eyebrow">Guest view</p><h2>Find a gift</h2>' +
    '<form class="form" id="filters"><div class="row"><label>Budget ($)<input type="number" min="1" max="10000" step=".01" name="budget" value="40" required></label>' +
    '<label>Destination state<select name="state">' + states.map(x=>option(x,'CA')).join('') + '</select></label></div>' +
    '<label>ZIP for fulfillment (optional)<input name="zip" inputmode="numeric" pattern="[0-9]{5}" maxlength="5"></label>' +
    '<label>Delivery deadline (optional)<input type="date" name="deadline" value="' + escapeHtml(current.event.date) + '"></label>' +
    '<label>Delivery method<select name="method"><option value="any">Any method</option><option value="shipping">Shipping · verify at retailer</option>' +
    '<option value="pickup">Store pickup · available offers</option><option value="digital">Digital gift</option></select></label>' +
    label('Refine interests (optional)','refine','',150) +
    '<label>Shopping month<select name="month"><option value="">Use deadline or current month</option>' +
    Array.from({length:12},(_,i)=>'<option value="' + (i+1) + '">' + new Intl.DateTimeFormat('en',{month:'long'}).format(new Date(2026,i,1)) + '</option>').join('') + '</select></label>' +
    '<label class="check"><input type="checkbox" name="strict"> Require an on-time delivery estimate</label>' +
    '<label class="check"><input type="checkbox" name="verified_only" checked> Walmart listings found only</label>' +
    '<label>Ranking<select name="strategy"><option value="personalized">Personalized matches</option><option value="popularity">Category popularity</option></select></label>' +
    '<button>Find gifts</button></form><details class="data-note"><summary>Shopping preferences</summary><div class="bar preference-buttons">' +
    '<button type="button" class="minor" id="save-shopper">Save filters</button><button type="button" class="minor" id="delete-shopper">Delete saved filters</button></div></details>' +
    '<p class="detail">ZIP checks: 94720 (Berkeley), 10001 (New York), 59601 (Helena). Recent observed prices and availability are used when present; other listings use reference prices. Retailers confirm final details.</p></aside>' +
    '<section class="stack"><h2>Gift clues</h2><div class="clues" id="clues"></div><h2>Recommended gifts</h2>' +
    '<div id="results" tabindex="-1" aria-live="polite"></div></section></div><section class="claims panel stack"><div class="bar spread">' +
    '<h2>Guest gift activity</h2><button type="button" class="minor" id="refresh">Refresh</button></div>' +
    '<p class="muted">Other guests’ names are hidden. Reservations last 24 hours. Mark your gift as bought after checkout.</p><div id="claims"></div></section>';
  const form=byId('filters'), fields=['budget','state','zip','method','refine','strategy'];
  const saved=deviceData(SHOPPER_KEY,{});
  for (const key of fields) if (saved[key]) form.elements.namedItem(key).value=saved[key];
  form.elements.zip.oninput=()=>syncZipState(form);
  syncZipState(form);
  form.onsubmit = e=>{e.preventDefault(); findGifts();};
  byId('save-shopper').onclick=()=>{
    if (!form.reportValidity()) return;
    const data=new FormData(form);
    localStorage.setItem(SHOPPER_KEY,JSON.stringify(Object.fromEntries(fields.map(key=>[key,data.get(key)]))));
    notice('Filters saved on this device.');
  };
  byId('delete-shopper').onclick=()=>{
    localStorage.removeItem(SHOPPER_KEY);
    form.reset();
    findGifts();
    notice('Saved filters deleted.');
  };
  byId('refresh').onclick=()=>refreshGuest(true).catch(error=>notice(error.message));
  renderGuestClues();
  activity();
  findGifts();
}
let chosenClue=null;
function renderGuestClues() {
  const c = current.event.clues;
  const exact=c.filter(clue=>clue.product_id);
  const blocked=new Map(current.activity.map(item=>[item.product_id,item]));
  if (chosenClue===null || (typeof chosenClue==='number' && (chosenClue>=c.length ||
      (c[chosenClue]?.product_id && blocked.has(c[chosenClue].product_id))))) {
    const theme=c.findIndex(clue=>!clue.product_id);
    chosenClue=exact.length?'exact':theme;
  }
  if (chosenClue==='exact' && !exact.length) chosenClue=c.findIndex(clue=>!clue.product_id);
  const remaining=exact.filter(clue=>!blocked.has(clue.product_id)).length;
  byId('clues').innerHTML = (exact.length ? '<button class="clue" type="button" data-clue="exact" aria-pressed="' +
    (chosenClue==='exact') + '">All exact gifts<span>' + remaining + ' of ' + exact.length + ' not reserved or bought</span></button>' : '') +
    (c.length ? c.map((clue,i)=>{
      const claim=blocked.get(clue.product_id);
      const status=claim ? (claim.status==='bought'?'Already bought':'Reserved') + (claim.mine?' by you':' by another guest') :
        (clue.product_id?'♥ I’d love this':'✦ Surprise me');
      return '<button class="clue" type="button" data-clue="' + i + '" aria-pressed="' + (i===chosenClue) +
        '"' + (claim?' disabled':'') + '>' + escapeHtml(clue.hint) + '<span>' + escapeHtml(status) + '</span></button>';
    }).join('') : '<p class="muted">Your host has shared their interests for you to explore.</p>');
  byId('clues').onclick=e=>{
    const btn=e.target.closest('[data-clue]');
    if (!btn || btn.disabled) return;
    chosenClue=btn.dataset.clue==='exact'?'exact':Number(btn.dataset.clue);
    renderGuestClues();
    byId('clues').querySelector('[aria-pressed=true]')?.focus();
    findGifts();
  };
}
function activity() {
  byId('claims').innerHTML = current.activity.length ? current.activity.map(item=>'<div class="claim bar spread"><div><strong>' +
    escapeHtml(item.title) + '</strong><p class="detail">' + (item.status==='bought'?'Marked bought':'Reserved') +
    ' by ' + (item.mine?'you':'a guest') + '</p>' + (item.gift_note?giftTag(item.gift_note):'') + '</div>' +
    (item.mine && item.status==='reserved' ? '<div class="bar">' + productLink(item) + '<button data-claim="confirm" data-product="' + escapeHtml(item.product_id) +
    '">I bought it</button><button class="minor" data-claim="release" data-product="' + escapeHtml(item.product_id) +
    '">Release</button></div>' : '') + '</div>').join('') : '<p class="muted">No gifts reserved yet.</p>';
  byId('claims').onclick=async e=>{
    const button=e.target.closest('[data-claim]');
    if (!button) return;
    button.disabled=true;
    try { await giftAction(button.dataset.claim,button.dataset.product); }
    catch(error) { notice(error.message); }
    finally { button.disabled=false; }
  };
}
async function refreshGuest(explicit=false) {
  const updated=await api('event');
  const differentEvent=JSON.stringify(current.event)!==JSON.stringify(updated.event);
  const differentActivity=JSON.stringify(current.activity)!==JSON.stringify(updated.activity);
  current=updated;
  if (differentEvent) { chosenClue=null; hero(current.event); renderGuestClues(); }
  if (differentActivity) { activity(); renderGuestClues(); }
  if (explicit || differentEvent || differentActivity) await findGifts({quiet:!explicit});
}
async function findGifts({quiet=false}={}) {
  const data = new FormData(byId('filters'));
  const now=new Date();
  const request = {clue:typeof chosenClue==='number'&&chosenClue>=0?chosenClue:null,exact_only:chosenClue==='exact',budget:Number(data.get('budget')),state:data.get('state'),zip:data.get('zip'),
    deadline:data.get('deadline'),strict:data.has('strict'),verified_only:data.has('verified_only'),strategy:data.get('strategy'),
    method:data.get('method'), refine:data.get('refine'),
    month:Number(data.get('month')) || (data.get('deadline')?null:now.getMonth()+1)};
  const version=++queryId;
  const target=byId('results');
  if (!quiet) target.textContent='Finding matching gifts…';
  try {
    const response = await api('recommend',request);
    if (version!==queryId) return;
    results=response;
    lastQuery=request;
    renderResults(false);
  } catch(error) {
    if (version===queryId) target.textContent=error.message;
  }
}
function renderResults(expanded) {
  const items=expanded?results.items:results.items.slice(0,3);
  const target=byId('results');
  const banner=fulfillmentSummary(results.fulfillment);
  if (!items.length) {
    target.innerHTML=banner+'<p class="empty">' + (lastQuery.deadline && lastQuery.strict ?
      'No gifts have an available on-time estimate. Uncheck the estimate requirement to see gifts with delivery to verify.' :
      'No available gift matches these choices. Try another clue, raise the budget, or check guest activity.') + '</p>';
    return;
  }
  target.innerHTML=banner+'<div class="cards">' + items.map(item=>'<article class="card"><span class="tag">' + escapeHtml(item.category || 'Other gifts') +
    '</span><h3>' + escapeHtml(item.title) + '</h3><p class="price">' + usd(item.price) +
    ' <span class="detail">' + (item.live_price?'observed price':'reference price') + '</span></p><p class="detail">' + (item.delivery_status === 'confirmed' ?
    'Estimated ' + escapeHtml(item.estimated_method || 'fulfillment') + ' · ' + escapeHtml(item.delivery_date) : (item.method_label?escapeHtml(item.method_label) + ' · ':'') + (item.delivery_status === 'unknown' ? 'Delivery date unverified' : 'Check timing at retailer')) + '</p>' +
    fulfillmentDetails(item) + '<details class="detail"><summary>Why it fits</summary><p>' + escapeHtml((item.reasons||[]).join(' ')) + '</p>' +
    (item.trend_signals?.length?'<p>Category signals · ' + escapeHtml(item.trend_signals.join(', ')) + '</p>':'') +
    Object.entries(item.matched_product_trends || {}).map(([source,signal])=>
      '<p>Verified ' + escapeHtml(source === 'amazon' ? 'Amazon item' : 'Google query') + ' signal · ' +
      escapeHtml(Number(signal.source_score).toFixed(1)) + ' / 100</p>').join('') + '</details>' +
    '<div class="bar"><button data-choose="' + escapeHtml(item.product_id) + '">Choose gift</button>' +
    productLink(item) + wishlistButton(item) + '</div></article>').join('') + '</div>' +
    (results.items.length>3 ? '<p class="more"><button type="button" class="minor" id="more">' +
    (expanded?'Show fewer gifts':'Show more gifts') + '</button></p>' : '');
  if (byId('more')) byId('more').onclick=()=>{
    renderResults(!expanded);
    if (expanded) byId('more').focus();
    else target.querySelector('.card:nth-child(4) button').focus();
  };
  target.onclick=e=>{
    if (handleWishlist(e)) return;
    const btn=e.target.closest('[data-choose]');
    if (btn) choose(results.items.find(item=>item.product_id===btn.dataset.choose));
  };
}
async function giftAction(action,product_id,note='') {
  current=await api('gift',{action,product_id,note,zip:lastQuery?.zip || '',method:lastQuery?.method || 'any'});
  activity(); renderGuestClues();
  await findGifts({quiet:true});
  notice({reserve:'Gift reserved for 24 hours.',confirm:'Marked bought for other guests.',release:'Reservation released.'}[action]);
}
function giftTag(note) {
  return '<div class="gift-tag"><span>✳ A gift for you</span><p>' + escapeHtml(note) + '</p></div>';
}
function choose(item) {
  const modal=byId('gift-dialog');
  modal.innerHTML='<div class="form"><div class="bar spread"><h2 id="gift-dialog-title">' + escapeHtml(item.title) +
    '</h2><button type="button" class="minor" id="close-dialog">Close</button></div>' +
    '<p class="muted">Reserve this gift and add it to your cart. Copy your note for the retailer or the package.</p>' +
    '<label>Gift note (optional)<textarea id="gift-note" maxlength="200" placeholder="' +
    escapeHtml('Happy '+current.event.occasion+', '+current.event.host+'!') + '"></textarea></label>' +
    '<div id="sticker-preview">' + giftTag('Your message will appear here.') + '</div>' +
    '<p id="gift-feedback" class="detail" role="status"></p><div id="gift-actions" class="bar">' +
    '<button type="button" id="copy-note" class="minor">Copy note</button><button type="button" id="reserve">Reserve &amp; add to cart</button></div></div>';
  byId('close-dialog').onclick=()=>modal.close();
  byId('gift-note').oninput=e=>{byId('sticker-preview').innerHTML=giftTag(e.target.value || 'Your message will appear here.');};
  byId('copy-note').onclick=async()=>{
    const field=byId('gift-note');
    if (!field.value.trim()) { field.focus(); return; }
    try { await navigator.clipboard.writeText(field.value); byId('gift-feedback').textContent='Note copied.'; }
    catch { field.select(); byId('gift-feedback').textContent='Note selected for copying.'; }
  };
  byId('reserve').onclick=async e=>{
    const button=e.currentTarget;
    button.disabled=true;
    try {
      checkCartSpace(item.product_id);
      await giftAction('reserve',item.product_id,byId('gift-note').value);
      addToCart(item.product_id);
      button.outerHTML='<a class="button" href="' + escapeHtml(sectionLink('cart')) + '">View cart</a>';
      byId('gift-feedback').textContent='Added to your cart. After retailer checkout, return to Guest view and select “I bought it.”';
      byId('gift-actions').querySelector('a').focus();
    } catch(error) {
      byId('gift-feedback').textContent=error.message;
      button.disabled=false;
      refreshGuest().catch(()=>{});
    }
  };
  modal.showModal();
}
async function start() {
  navigation();
  if (section==='shop') { shopPage(); return; }
  if (section==='cart') { cartPage(); return; }
  if (section==='wishlist') { wishlistPage(); return; }
  if (!token) {
    if (section==='guest') join();
    else if (section==='host') {
      try { editor({},await api('catalog')); }
      catch(error) { editor(); notice(error.message); }
    } else eventsHome();
    return;
  }
  try {
    current=await api('event');
    if (current.role==='host') {
      hero(current.event);
      if (hostToken) rememberHost(hostToken,current.event.title);
      byId('nav-guest').href=eventLink('invite',current.invite);
      byId('nav-guest').target='_blank';
      byId('nav-guest').rel='noopener noreferrer';
      editor(current.event,await api('catalog'));
    } else guestPage();
  } catch (error) {
    if (invite) { localStorage.removeItem(storageKey); token=''; join(); }
    else editor();
    notice(error.message);
  }
}
window.addEventListener('hashchange',()=>location.reload());
window.addEventListener('storage',e=>{if (e.key===CART_KEY) updateCartCount();});
setInterval(()=>{if (!document.hidden && current?.role==='guest') refreshGuest().catch(()=>{});},15000);
start();
