// Leaving the page (a reload, or another address) cancels the requests that are still going. In Firefox the page stays
// on screen until the next one comes, and a cancelled request fails with no response, so the API service would show
// "Could not parse API response" for it. The app leaves the page through these functions, and the API service ignores a
// request that fails with no response once the page is being left (see isLeavingPage).
let leaving = false;

export const reloadPage = () => {
    leaving = true;
    window.location.reload();
};

export const goToPage = (url: string) => {
    leaving = true;
    window.location.assign(url);
};

export const isLeavingPage = () => leaving;

// Back to a page that the browser kept (the back/forward cache): it is not being left any more
window.addEventListener("pageshow", (event: PageTransitionEvent) => {
    if (event.persisted) {
        leaving = false;
    }
});
