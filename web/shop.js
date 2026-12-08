'use strict';

const CART_KEY = 'gift-together-cart-v1';
const WISHLIST_KEY = 'gift-together-wishlist-v1';
const MAX_CART_ITEMS = 75;

function readCart(key=CART_KEY) {
  try {
    const ids=JSON.parse(localStorage.getItem(key) || '[]');
    return Array.isArray(ids) ? [...new Set(ids.filter(id=>typeof id==='string' && id.length<=80))].slice(0,MAX_CART_ITEMS) : [];
  } catch {
    return [];
  }
}

function saveCart(ids) {
  localStorage.setItem(CART_KEY,JSON.stringify(ids));
  updateCartCount();
}

function updateCartCount() {
  byId('cart-count').textContent=readCart().length;
}

function checkCartSpace(productId) {
  const ids=readCart();
  if (!ids.includes(productId) && ids.length>=MAX_CART_ITEMS) throw new Error('Remove an item before adding another gift.');
}

function addToCart(productId) {
  checkCartSpace(productId);
  saveCart([...new Set([...readCart(),productId])]);
}

function walmartBroken(id) {
  try {return JSON.parse(localStorage.getItem('giftTogetherBrokenWalmart')||'[]').includes(String(id));} catch {return false;}
}
function productLink(item) {
  const broken = item.retailer==='Walmart' && walmartBroken(item.product_id);
  if (broken) item={...item,url:null,walmart_listing_status:'unavailable',walmart_listing_note:'Not available on Walmart · broken link reported on this device'};

  const text = 'Link to ' + (item.retailer || 'retailer');
  const direct = item.url ? '<a class="button minor" href="' + escapeHtml(item.url) +
    '" target="_blank" rel="noopener noreferrer">' + escapeHtml(text) + '</a>' : '';
  const search = item.search_url ? '<a class="listing-fallback" href="' + escapeHtml(item.search_url) +
    '" target="_blank" rel="noopener noreferrer">Find similar in Walmart</a>' : '';
  const alternatives = item.alternatives?.length ? '<details class="retailer-options"><summary>Try another website</summary>' +
    '<div class="retailer-options-list">' + item.alternatives.map(link=>'<div class="retailer-option"><a class="button minor" href="' +
    escapeHtml(link.url) + '" target="_blank" rel="noopener noreferrer">Link to ' + escapeHtml(link.retailer) + '</a><span class="detail">' +
    (link.kind==='listing'?'Matched listing · Check availability':'Search for similar items') +
    '</span></div>').join('') + '</div></details>' : '';
  const status = item.walmart_listing_note ? '<p class="listing-status ' +
    (item.walmart_listing_status==='unavailable'?'listing-unavailable':'') + '">' + escapeHtml(item.walmart_listing_note) + '</p>' : '';
  const similar = item.walmart_similar_listing ? '<a class="listing-fallback" href="' +
    escapeHtml(item.walmart_similar_listing.url) + '" target="_blank" rel="noopener noreferrer">View similar item on Walmart: ' +
    escapeHtml(item.walmart_similar_listing.title) + '</a><p class="detail">Different product; confirm before buying or reserving.</p>' : '';
  const report = item.retailer==='Walmart' && item.url ? '<button type="button" class="minor listing-report" data-broken-walmart="' + escapeHtml(item.product_id) + '">Report broken Walmart link</button>' : '';
  return '<div class="listing-links" data-listing-id="' + escapeHtml(item.product_id) + '">' + status + direct + search + similar + alternatives + report + '</div>';
}

function wishlistButton(item) {
  const saved=readCart(WISHLIST_KEY).includes(item.product_id);
  return '<button type="button" class="minor" data-wish="' + escapeHtml(item.product_id) +
    '" aria-pressed="' + saved + '">' + (saved?'Saved to wishlist':'Save to wishlist') + '</button>';
}

function handleWishlist(event) {
  const button=event.target.closest('[data-wish]');
  if (!button) return false;
  const id=button.dataset.wish;
  const ids=readCart(WISHLIST_KEY);
  const removing=ids.includes(id);
  if (!removing && ids.length>=MAX_CART_ITEMS) {
    notice('Remove a gift before saving another.');
    return true;
  }
  localStorage.setItem(WISHLIST_KEY,JSON.stringify(removing?ids.filter(key=>key!==id):[...ids,id]));
  button.setAttribute('aria-pressed',String(!removing));
  button.textContent=removing?'Save to wishlist':'Saved to wishlist';
  notice(removing?'Gift removed from your wishlist.':'Gift saved to your wishlist on this device.');
  return true;
}

async function wishlistPage() {
  byId('page').innerHTML='<section class="panel stack"><h2>Your wishlist</h2><div class="stack" id="wishlist-items" aria-live="polite">Loading wishlist…</div></section>';
  const target=byId('wishlist-items'), ids=readCart(WISHLIST_KEY);
  if (!ids.length) {
    target.innerHTML='<p class="muted">Save gifts here while you decide.</p>';
    return;
  }
  try {
    const items=await api('cart',{ids});
    target.innerHTML='<div class="cards shop-grid">' + items.map(shopCard).join('') + '</div>' +
      (items.length<ids.length?'<p class="detail">Some saved listings are no longer in the catalog.</p><button type="button" class="minor" id="clear-missing">Remove unavailable listings</button>':'');
    if (byId('clear-missing')) byId('clear-missing').onclick=()=>{
      localStorage.setItem(WISHLIST_KEY,JSON.stringify(items.map(item=>item.product_id)));
      wishlistPage();
    };
    target.onclick=e=>{
      if (handleWishlist(e)) { wishlistPage(); return; }
      const button=e.target.closest('[data-add-cart]');
      if (button) addFromCard(button);
    };
  } catch(error) { target.textContent=error.message; }
}

function addFromCard(button) {
  try {
    addToCart(button.dataset.addCart);
    button.disabled=true;
    button.textContent='In cart';
    notice('Added to your Gift Together cart.');
  } catch(error) { notice(error.message); }
}

function downloadGiftTag(note) {
  const contents='<!doctype html><html lang="en"><meta charset="utf-8"><title>Gift tag</title>' +
    '<style>body{font:18px system-ui;color:#182341}.gift-tag{max-width:3.4in;border:2px dashed #294acb;border-radius:12px;padding:18px}.gift-tag p{white-space:pre-wrap;overflow-wrap:anywhere}.gift-tag span{font-weight:800}</style>' +
    giftTag(note) + '</html>';
  const url=URL.createObjectURL(new Blob([contents],{type:'text/html'}));
  const link=document.createElement('a');
  link.href=url; link.download='gift-tag.html'; link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}

function syncZipState(form) {
  const zips={'94720':'CA','10001':'NY','59601':'MT'};
  const state=zips[form.elements.zip.value];
  if (state) form.elements.state.value=state;
}
function fulfillmentSummary(summary) {
  if (!summary?.zip) return '<p class="data-note detail">Enter a ZIP to see recent availability and delivery observations.</p>';
  return '<p class="data-note detail">' + (summary.checked_count ?
    'ZIP ' + escapeHtml(summary.zip) + ' · Recent Walmart observations for ' + summary.checked_count + ' listings. Other items are unverified.' :
    'ZIP ' + escapeHtml(summary.zip) + ' · No unexpired destination-specific observations. Stock and delivery are unverified.') + '</p>';
}
function fulfillmentDetails(item) {
  if (!item.live_zip) return '<p class="detail">Stock and delivery unverified</p>';
  const checked=item.fulfillment_checked_at ? new Date(item.fulfillment_checked_at).toLocaleString() : '';
  const lines=[item.delivery_text,item.pickup_text].filter(Boolean);
  return '<div class="data-note detail"><strong>' + (item.availability_status==='in_stock'?'In stock when checked':'Availability unverified') +
    ' · ZIP ' + escapeHtml(item.live_zip) + '</strong>' +
    (item.estimated_date?'<p>Earliest matching ' + escapeHtml(item.estimated_method) + ' estimate: ' + escapeHtml(item.estimated_date) + '</p>':'') +
    lines.map(text=>'<p>'+escapeHtml(text)+'</p>').join('') +
    (item.rating!=null?'<p>Rating ' + escapeHtml(item.rating) + '/5' + (item.review_count!=null?' · '+escapeHtml(item.review_count)+' reviews':'')+'</p>':'') +
    (checked?'<p>Checked ' + escapeHtml(checked) + ' · confirm at retailer</p>':'') + '</div>';
}
function shopPage() {
  const page=byId('page');
  page.innerHTML='<section class="stack"><div class="bar spread"><div><h2>Shop popular gifts</h2>' +
    '<p class="muted">Browse current Walmart listings first. Uncheck “Walmart listings found only” to explore historical gift ideas with search alternatives.</p></div>' +
    '<a class="button" href="' + escapeHtml(sectionLink('events')) + '">Plan a gift together</a></div>' +
    '<form id="shop-filters" class="shop-filters panel"><label>Category<select id="shop-category" name="category"><option value="">All categories</option></select></label>' +
    '<label>State<select name="state">' + states.map(value=>option(value,'CA')).join('') + '</select></label>' +
    '<label>ZIP (optional)<input name="zip" inputmode="numeric" pattern="[0-9]{5}" maxlength="5" placeholder="94720"></label>' +
    '<label>Shopping month<select name="month">' + Array.from({length:12},(_,i)=>'<option value="' + (i+1) + '"' +
    (new Date().getMonth()===i?' selected':'') + '>' + new Intl.DateTimeFormat('en',{month:'long'}).format(new Date(2026,i,1)) + '</option>').join('') +
    '</select></label><label>Search products<input name="search" maxlength="100" placeholder="Search gift names"></label>' +
    '<label class="check"><input name="verified_only" type="checkbox" checked> Walmart listings found only</label>' +
    '<button>Apply filters</button></form><div id="shop-results" class="stack" aria-live="polite"></div></section>';
  const form=byId('shop-filters'), target=byId('shop-results');
  let items=[], version=0, query;
  const load = async (request,append=false)=>{
    const attempt=++version;
    if (!append) target.textContent='Finding popular gifts…';
    try {
      const result=await api('shop',request);
      if (attempt!==version) return;
      items=append?[...items,...result.items]:result.items;
      byId('shop-category').innerHTML='<option value="">All categories</option>' + result.categories.map(value=>option(value,request.category)).join('');
      target.innerHTML=fulfillmentSummary(result.fulfillment)+'<p class="muted">' + result.total.toLocaleString() + ' matching listings · Observed or reference prices</p>' +
        (items.length?'<div class="cards shop-grid">'+items.map(shopCard).join('')+'</div>':'<p class="empty">No matching gifts. Try a different category or search.</p>') +
        (items.length<result.total?'<div><button class="minor" id="shop-more">Show more gifts</button></div>':'');
      if (append) target.querySelector('.shop-card:nth-child(' + (request.offset+1) + ') button')?.focus();
      if (byId('shop-more')) byId('shop-more').onclick=e=>{
        e.currentTarget.disabled=true;
        load({...query,offset:items.length},true);
      };
    } catch (error) {
      if (attempt!==version) return;
      if (append) {
        notice(error.message);
        if (byId('shop-more')) byId('shop-more').disabled=false;
      } else {
        target.textContent=error.message;
      }
    }
  };
  const search = ()=>{
    query=Object.fromEntries(new FormData(form));
    query.month=Number(query.month);
    query.verified_only=form.elements.verified_only.checked;
    load(query);
  };
  form.elements.zip.oninput=()=>syncZipState(form);
  form.onsubmit=e=>{e.preventDefault(); search();};
  target.onclick=e=>{
    if (handleWishlist(e)) return;
    const button=e.target.closest('[data-add-cart]');
    if (button) addFromCard(button);
  };
  search();
}

function shopCard(item) {
  const inCart=readCart().includes(item.product_id);
  const image=item.image_url?'<img src="' + escapeHtml(item.image_url) + '" alt="" loading="lazy">':'<span aria-hidden="true">✳</span>';
  return '<article class="card shop-card"><div class="product-thumb">' + image + '</div>' +
    '<p class="tag">' + escapeHtml(item.category || 'Other gifts') + '</p><h3>' + escapeHtml(item.title) +
    '</h3><p class="detail">' + escapeHtml(item.retailer) + '</p><p class="price">' + usd(item.price) + ' <span class="detail">' + (item.live_price?'observed price':'reference price') + '</span></p>' + fulfillmentDetails(item) +
    (item.popularity_score===null?'':'<p class="detail">Category popularity · ' + Math.round(item.popularity_score*100) + '/100</p>') +
    '<div class="bar shop-actions"><button data-add-cart="' + escapeHtml(item.product_id) + '"' + (inCart?' disabled':'') +
    '>' + (inCart?'In cart':'Add to cart') + '</button>' + productLink(item) + wishlistButton(item) + '</div></article>';
}

async function cartPage() {
  const page=byId('page');
  page.innerHTML='<section class="panel stack"><h2>Your gift cart</h2><div id="cart-items" class="stack" aria-live="polite">Loading cart…</div></section>';
  const target=byId('cart-items');
  const ids=readCart();
  if (!ids.length) {
    target.innerHTML='<p class="muted">Your cart is empty.</p><div><a class="button" href="' +
      escapeHtml(sectionLink('shop')) + '">Shop gifts</a></div>';
    return;
  }
  try {
    const items=await api('cart',{ids});
    const known=new Set(items.map(item=>item.product_id));
    target.innerHTML='<p class="muted">Check out with the retailer. If a listing is gone, search Walmart or expand Try another website for alternatives.</p>' +
      items.map(item=>'<article class="cart-row bar spread"><div><h3>' + escapeHtml(item.title) + '</h3><p class="detail">' +
      escapeHtml(item.retailer) + ' · ' + usd(item.price) + ' reference price</p>' +
      (item.gift_note ? giftTag(item.gift_note) + '<button class="minor" data-download-tag="' + escapeHtml(item.product_id) + '">Download printable tag</button>' : '') +
      '</div><div class="bar">' + productLink(item) +
      (item.cart_url?'<a class="button" href="' + escapeHtml(item.cart_url) + '" target="_blank" rel="noopener noreferrer">Add on Walmart</a>':'') +
      '<button type="button" class="minor" data-remove-cart="' + escapeHtml(item.product_id) + '">Remove</button></div></article>').join('') +
      ids.filter(id=>!known.has(id)).map(id=>'<div class="cart-row bar spread"><p>Item no longer in the catalog</p><button class="minor" data-remove-cart="' +
      escapeHtml(id) + '">Remove unavailable item</button></div>').join('') +
      (items.length?'<div class="cart-row bar spread"><div><strong>' + usd(items.reduce((total,item)=>total+item.price,0)) +
      ' reference subtotal</strong><p class="detail">Each retailer confirms current prices, fulfillment and tax.</p></div>' +
      (items.some(item=>item.retailer==='Walmart')?'<a class="button" href="https://www.walmart.com/cart" target="_blank" rel="noopener noreferrer">Open Walmart cart</a>':'') + '</div>':'');
    target.onclick=e=>{
      const tag=e.target.closest('[data-download-tag]');
      if (tag) { downloadGiftTag(items.find(item=>item.product_id===tag.dataset.downloadTag).gift_note); return; }
      const button=e.target.closest('[data-remove-cart]');
      if (!button) return;
      saveCart(readCart().filter(id=>id!==button.dataset.removeCart));
      cartPage();
    };
  } catch (error) {
    target.textContent=error.message;
  }
}

// A visitor can hide a broken link for this browser without altering the shared registry.
document.addEventListener('click',event=>{
  const button=event.target.closest('[data-broken-walmart]');
  if (!button) return;
  const id=button.dataset.brokenWalmart;
  try {
    const old=JSON.parse(localStorage.getItem('giftTogetherBrokenWalmart')||'[]');
    localStorage.setItem('giftTogetherBrokenWalmart',JSON.stringify([...new Set([...old,id])]));
  } catch { /* Still update the current card. */ }
  for (const wrapper of document.querySelectorAll('[data-listing-id]')) {
    if(wrapper.dataset.listingId!==id) continue;
    wrapper.querySelector('.listing-status')?.remove();
    wrapper.querySelector('a.button.minor')?.remove();
    wrapper.querySelector('[data-broken-walmart]')?.remove();
    const p=document.createElement('p');p.className='listing-status listing-unavailable';
    p.textContent='Not available on Walmart · broken link reported on this device';
    wrapper.prepend(p);
  }
  notice('Broken Walmart link hidden on this device. Search options are still available.');
});
