/* =========================================================
   GIFTS MARKETPLACE LOGIC
   ========================================================= */
const RAILWAY_URL = `/api/gifts`;

let currentGiftFilter = 'all';
let selectedGift = null;
let giftQuantity = 1;
let liveGifts = [];                 
let filteredGifts = [];
let displayedCount = 0;
const BATCH_SIZE = 50;              
let currentOffset = 0;              
let isLoadingMore = false;
let hasMoreGifts = true;            
let giftsObserver = null;

async function fetchNextPageFromServer() {
  if (isLoadingMore || !hasMoreGifts) return { success: false, error: 'Already loading or no more' };
  isLoadingMore = true;
  try {
    const url = `${RAILWAY_URL}?offset=${currentOffset}&limit=${BATCH_SIZE}`;
    const response = await fetch(url);
    const data = await response.json();
    
    if (data.status !== "success" || !Array.isArray(data.data)) {
      throw new Error(data.message || 'Failed to load gifts');
    }

    const newGifts = data.data.map(gift => ({
      id: gift.name + (gift.link || Math.random()),  
      name: gift.name || 'Gift',
      price: gift.price,
      image: gift.image_url || '',
      link: gift.link || '',
      bg_color: gift.bg_color || '#1c1c1e',
      popularity: Math.random() * 100,
      stock: 100
    }));

    if (newGifts.length === 0) {
      hasMoreGifts = false;
      isLoadingMore = false;
      return { success: true, empty: true };
    }

    const existingLinks = new Set(liveGifts.map(g => g.link));
    const uniqueNew = newGifts.filter(g => !existingLinks.has(g.link));
    
    liveGifts = liveGifts.concat(uniqueNew);
    currentOffset += BATCH_SIZE;

    if (newGifts.length < BATCH_SIZE) {
      hasMoreGifts = false;
    }

    isLoadingMore = false;
    return { success: true };
  } catch (e) {
    console.error('Error fetching gifts page:', e);
    isLoadingMore = false;
    return { success: false, error: e.message };
  }
}

// ... (بقیه توابع بدون تغییر) ...

async function renderGifts(filter = 'all') {
  const grid = document.getElementById('gifts-grid');
  liveGifts = [];
  filteredGifts = [];
  displayedCount = 0;
  currentOffset = 0;
  hasMoreGifts = true;
  isLoadingMore = false;
  
  if (giftsObserver) {
    giftsObserver.disconnect();
    giftsObserver = null;
  }
  
  grid.innerHTML = '<div style="text-align:center; padding: 40px 20px; color: #888; grid-column: 1/-1;">Loading gifts...</div>';
  const result = await fetchNextPageFromServer();
  
  if (!result.success) {
    // نمایش خطای دقیق و دکمه تلاش مجدد
    grid.innerHTML = `
      <div style="text-align:center; padding: 40px 20px; color: #ff6b6b; grid-column: 1/-1;">
        <div style="font-size:16px; font-weight:700; margin-bottom:10px;">Failed to load gifts</div>
        <div style="font-size:13px; color:#aaa; margin-bottom:20px;">${result.error || 'Unknown error'}</div>
        <button onclick="renderGifts('${filter}')" style="background:#8b5cf6; color:#fff; border:none; padding:12px 24px; border-radius:12px; font-weight:700; cursor:pointer;">Try Again</button>
      </div>
    `;
    return;
  }
  
  if (liveGifts.length === 0) {
    grid.innerHTML = '<div style="text-align:center; padding: 40px; color: #ff6b6b; grid-column: 1/-1;">No gifts found.</div>';
    return;
  }
  
  applyGiftFilter(filter);
  grid.innerHTML = '';
  appendNextBatch();
}
