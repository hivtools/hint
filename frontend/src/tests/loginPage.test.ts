// The login page is the same file for everyone, and its script fills in what changes
import page from "../../login.html?raw";

describe("the login page", () => {
    it("has the single sign-on button, the form of the dev users and the guest button", () => {
        expect(page).toContain('id="sso-login"');
        expect(page).toContain('action="/dev-login"');
        expect(page).toContain("Continue as guest");
    });

    it("puts text from its address in as text, never as HTML", () => {
        // The message of an ended session comes from the query string, so anyone can make a link with any message in it
        expect(page).toContain("textContent");
        expect(page).not.toContain("innerHTML");
    });

    it("has no password form", () => {
        expect(page).not.toContain('type="password"');
        expect(page).not.toContain("/callback/formClient");
    });
});
