import type {AxiosHeaders} from "axios";
import {api} from "../app/apiService";
import {mockAxios, mockError, mockFailure, mockRootState, mockSuccess} from "./mocks";
import {freezer} from '../app/utils';
import type {Mock} from "vitest";
import {sessionStorageManager} from "../app/sessionStorageManager";
import {isLeavingPage, reloadPage} from "../app/leavePage";

const rootState = mockRootState();

describe("ApiService", () => {

    beforeEach(() => {
        console.log = vi.fn();
        console.warn = vi.fn();
        mockAxios.reset();
        sessionStorage.clear();
        // Some tests leave the page (redirects and reloads): each test starts on a page that is not being left
        window.dispatchEvent(Object.assign(new Event("pageshow"), {persisted: true}));
    });

    afterEach(() => {
        (console.log as Mock).mockClear();
        (console.warn as Mock).mockClear();
        vi.clearAllMocks();
    });

    it("console logs error", async () => {
        mockAxios.onGet(`/baseline/`)
            .reply(500, mockFailure("some error message"));

        try {
            await api({commit: vi.fn(), rootState} as any)
                .get("/baseline/")
        } catch {
            // The request fails. This test checks only the warning.
        }
        expect((console.warn as Mock).mock.calls[0][0])
            .toBe("No error handler registered for request /baseline/.");
        expect((console.log as Mock).mock.calls[0][0].errors[0].detail)
            .toBe("some error message");
    });

    it("commits the the first error message to errors module by default", async () => {

        mockAxios.onGet(`/unusual/`)
            .reply(500, mockFailure("some error message"));

        const commit = vi.fn();

        await api({commit, rootState} as any)
            .get("/unusual/");

        expect((console.warn as Mock).mock.calls[0][0])
            .toBe("No error handler registered for request /unusual/.");

        expect(commit.mock.calls.length).toBe(1);
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: `errors/ErrorAdded`,
            payload: mockError("some error message")
        });
        expect(commit.mock.calls[0][1]).toStrictEqual({root: true});
    });

    it("if no first error message, commits a default error message to errors module by default", async () => {

        const failure = {
            data: {},
            status: "failure",
            errors: []
        };
        mockAxios.onGet(`/unusual/`)
            .reply(500, failure);

        const commit = vi.fn();

        await api({commit, rootState} as any)
            .get("/unusual/");

        expect((console.warn as Mock).mock.calls[0][0])
            .toBe("No error handler registered for request /unusual/.");

        expect(commit.mock.calls.length).toBe(1);
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: `errors/ErrorAdded`,
            payload: {
                error: "MALFORMED_RESPONSE",
                detail: "API response failed but did not contain any error information. Please contact support.",
            }
        });
        expect(commit.mock.calls[0][1]).toStrictEqual({root: true});
    });

    it("commits the first error with the specified type if well formatted", async () => {

        mockAxios.onGet(`/baseline/`)
            .reply(500, mockFailure("some error message"));

        let committedType: any = false;
        let committedPayload: any = false;

        const commit = ({type, payload}: any) => {
            committedType = type;
            committedPayload = payload;
        };

        await api({commit, rootState} as any)
            .withError("TEST_TYPE")
            .get("/baseline/");

        expect(committedType).toBe("TEST_TYPE");
        expect(committedPayload).toStrictEqual(mockError("some error message"));
    });

    it("commits the error type if the error detail is missing", async () => {

        mockAxios.onGet(`/baseline/`)
            .reply(500, mockFailure(null as any));

        let committedType: any = false;
        let committedPayload: any = false;

        const commit = ({type, payload}: any) => {
            committedType = type;
            committedPayload = payload;
        };

        await api({commit, rootState} as any)
            .withError("TEST_TYPE")
            .get("/baseline/");

        expect(committedType).toBe("TEST_TYPE");
        expect(committedPayload).toStrictEqual({error: "OTHER_ERROR", detail: null});
    });

    it("posts a Blob as it is, labelled with the Blob's type", async () => {
        mockAxios.onPost("/thing").reply(200, mockSuccess(true));
        const body = new Blob(['{"a":1}'], {type: "application/json"});

        await api({commit: vi.fn(), rootState} as any).ignoreSuccess().ignoreErrors().postAndReturn("/thing", body);

        expect(mockAxios.history.post[0].data).toBe(body);
        expect(mockAxios.history.post[0].headers!["Content-Type"]).toBe("application/json");
        // The other headers are still sent
        expect(mockAxios.history.post[0].headers!["Accept-Language"]).toBe("en");
    });

    it("sends the version the tab is working on with every kind of request", async () => {
        sessionStorageManager.saveVersionId("tab-version");
        mockAxios.onGet("/thing").reply(200, mockSuccess(true));
        mockAxios.onPost("/thing").reply(200, mockSuccess(true));
        mockAxios.onDelete("/thing").reply(200, mockSuccess(true));

        await api({commit: vi.fn(), rootState} as any).ignoreSuccess().ignoreErrors().get("/thing");
        await api({commit: vi.fn(), rootState} as any).ignoreSuccess().ignoreErrors().postAndReturn("/thing", {a: 1});
        await api({commit: vi.fn(), rootState} as any).ignoreSuccess().ignoreErrors().delete("/thing");

        expect(mockAxios.history.get[0].headers!["X-Version-Id"]).toBe("tab-version");
        expect(mockAxios.history.post[0].headers!["X-Version-Id"]).toBe("tab-version");
        expect(mockAxios.history.delete[0].headers!["X-Version-Id"]).toBe("tab-version");
        expect(mockAxios.history.delete[0].headers!["Accept-Language"]).toBe("en");
    });

    it("sends no version header if the tab has no version", async () => {
        mockAxios.onGet("/thing").reply(200, mockSuccess(true));

        await api({commit: vi.fn(), rootState} as any).ignoreSuccess().ignoreErrors().get("/thing");

        expect(Object.keys(mockAxios.history.get[0].headers!)).not.toContain("X-Version-Id");
    });

    it("forgets the tab and starts again when the server says the version cannot be used", async () => {
        sessionStorageManager.saveVersionId("tab-version");
        sessionStorageManager.savePartialState({});
        delete (window as any).location
        window.location = {...window.location, assign: vi.fn()} as any;
        const commit = vi.fn();
        mockAxios.onPost("/baseline/pjnz").reply(403, {
            status: "failure", data: {},
            errors: [{error: "INVALID_VERSION", detail: "The version cannot be used by this user."}]
        });

        await api({commit, rootState} as any).ignoreSuccess().postAndReturn("/baseline/pjnz", {});

        expect(window.location.assign).toHaveBeenCalledWith("/");
        expect(sessionStorageManager.getVersionId()).toBe(null);
        expect(sessionStorageManager.getState("some.user@example.com")).toBe(null);
        // no error is shown, as the page is about to reload
        expect(commit).not.toHaveBeenCalled();
    });

    it("does not treat other 403 responses as a version error", async () => {
        sessionStorageManager.saveVersionId("tab-version");
        delete (window as any).location
        window.location = {...window.location, assign: vi.fn()} as any;
        const commit = vi.fn();
        mockAxios.onGet("/thing").reply(403, mockFailure("not allowed"));

        await api({commit, rootState} as any).ignoreSuccess().withError("TestError" as any).get("/thing");

        expect(window.location.assign).not.toHaveBeenCalled();
        expect(sessionStorageManager.getVersionId()).toBe("tab-version");
        expect(commit.mock.calls[0][0].type).toBe("TestError");
    });

    describe("a request that fails with no response", () => {
        const realLocation = window.location;

        beforeEach(() => {
            delete (window as any).location;
            window.location = {...realLocation, reload: vi.fn(), assign: vi.fn()} as any;
        });

        afterEach(() => {
            window.location = realLocation as any;
        });

        it("is shown as an error while the page stays", async () => {
            mockAxios.onGet("/baseline/").networkError();
            const commit = vi.fn();

            await api({commit, rootState} as any).withError("TestError" as any).get("/baseline/");

            expect(commit.mock.calls[0][0]).toStrictEqual({
                type: "errors/ErrorAdded",
                payload: {error: "MALFORMED_RESPONSE", detail: "Could not parse API response. Please contact support."}
            });
        });

        it("is ignored once the page is being left, as the browser cancels it", async () => {
            mockAxios.onGet("/baseline/").abortRequest();
            const commit = vi.fn();

            reloadPage();
            await api({commit, rootState} as any).withError("TestError" as any).get("/baseline/");

            expect(window.location.reload).toHaveBeenCalled();
            expect(commit).not.toHaveBeenCalled();
        });

        it("is shown again after the browser brings the page back from its cache", async () => {
            mockAxios.onGet("/baseline/").networkError();
            const commit = vi.fn();

            reloadPage();
            window.dispatchEvent(Object.assign(new Event("pageshow"), {persisted: true}));
            await api({commit, rootState} as any).withError("TestError" as any).get("/baseline/");

            expect(isLeavingPage()).toBe(false);
            expect(commit.mock.calls[0][0].type).toBe("errors/ErrorAdded");
        });
    });

    it("shows an error response even while the page is being left", async () => {
        const realLocation = window.location;
        delete (window as any).location;
        window.location = {...realLocation, reload: vi.fn()} as any;
        mockAxios.onGet("/baseline/").reply(500, mockFailure("some error message"));
        const commit = vi.fn();

        reloadPage();
        await api({commit, rootState} as any).withError("TestError" as any).get("/baseline/");

        expect(commit.mock.calls[0][0]).toStrictEqual({type: "TestError", payload: mockError("some error message")});
        window.location = realLocation as any;
    });

    it("can redirect to login when 401 response is received", async () => {
        const realLocation = window.location
        delete (window as any).location
        window.location = {...window.location, assign: vi.fn()} as any;

        mockAxios.onGet("/baseline/")
            .reply(401, null);
        expect(window.location.assign).not.toHaveBeenCalled()

        const commit = vi.fn();
        await api({commit, rootState} as any)
            .get("/baseline/");

        expect(window.location.assign).toHaveBeenCalledWith("/login?error=SessionExpired" +
            "&message=Your%20session%20has%20expired.%20Please%20log%20in%20again.")

        window.location = realLocation as any;
    });

    it("commits the success response with the specified type", async () => {

        mockAxios.onGet(`/baseline/`)
            .reply(200, mockSuccess(true));

        let committedType: any = false;
        let committedPayload: any = false;
        let committedOptions: any = null;
        const commit = ({type, payload}: any, options?: any) => {
            committedType = type;
            committedPayload = payload;
            committedOptions = options;
        };

        await api({commit, rootState} as any)
            .withSuccess("TEST_TYPE")
            .get("/baseline/");

        expect(committedType).toBe("TEST_TYPE");
        expect(committedPayload).toBe(true);
        expect(committedOptions).toStrictEqual({ root: false });
    });

    it("can use payload handlers for success", async () => {
        const successObj = { test: "hello" };
        mockAxios.onGet(`/success/`)
            .reply(200, mockSuccess(successObj));

        let committedType: any = false;
        let committedPayload: any = false;
        let committedOptions: any = null;
        const commit = ({type, payload}: any, options?: any) => {
            committedType = type;
            committedPayload = payload;
            committedOptions = options;
        };

        await api({commit, rootState} as any)
            .withSuccess("TEST_TYPE", false, (data: typeof successObj) => data.test + " world")
            .get("/success/");

        expect(committedType).toBe("TEST_TYPE");
        expect(committedPayload).toBe("hello world");
        expect(committedOptions).toStrictEqual({ root: false });
    });

    it("can use payload handlers for failure", async () => {
        const errMsg = "hello";
        mockAxios.onGet(`/failure/`)
            .reply(500, mockFailure(errMsg));
        
        let committedType: any = false;
        let committedPayload: any = false;
        let committedOptions: any = null;
        const commit = ({type, payload}: any, options?: any) => {
            committedType = type;
            committedPayload = payload;
            committedOptions = options;
        };

        await api({commit, rootState} as any)
            .withError("TEST_TYPE", false, (data) => data.detail + " world")
            .get("/failure/");

        expect(committedType).toBe("TEST_TYPE");
        expect(committedPayload).toBe("hello world");
        expect(committedOptions).toStrictEqual({ root: false });
    });

    it("commits the success response with the specified type with root options", async () => {

        mockAxios.onGet(`/baseline/`)
            .reply(200, mockSuccess(true));

        let committedType: any = false;
        let committedPayload: any = false;
        let committedOptions: any = null;
        const commit = ({type, payload}: any, options?: any) => {
            committedType = type;
            committedPayload = payload;
            committedOptions = options;
        };

        await api({commit, rootState} as any)
            .withSuccess("TEST_TYPE", true)
            .get("/baseline/");

        expect(committedType).toBe("TEST_TYPE");
        expect(committedPayload).toBe(true);
        expect(committedOptions).toStrictEqual({root: true});
    });

    it("commits the error response with the specified type with root options", async () => {
        mockAxios.onGet(`/baseline/`)
            .reply(500, mockFailure("TEST"));

        let committedType: any = false;
        let committedPayload: any = false;
        let committedOptions: any = null;
        const commit = ({type, payload}: any, options?: any) => {
            committedType = type;
            committedPayload = payload;
            committedOptions = options;
        };

        await api({commit, rootState} as any)
            .withError("TEST_TYPE", true)
            .get("/baseline/");

        expect(committedType).toBe("TEST_TYPE");
        expect(committedPayload.detail).toBe("TEST");
        expect(committedOptions).toStrictEqual({root: true});
    });

    it("returns the response object", async () => {

        mockAxios.onGet(`/baseline/`)
            .reply(200, mockSuccess("TEST"));

        const commit = vi.fn();
        const response = await api({commit, rootState} as any)
            .withSuccess("TEST_TYPE")
            .get("/baseline/");

        expect(response).toStrictEqual({data: "TEST", errors: [], status: "success"});
    });

    it("deep freezes the response object if requested", async () => {

        const fakeData = {name: "d1"};
        const mockResponse = mockSuccess(fakeData);
        mockAxios.onGet(`/baseline/`)
            .reply(200, mockResponse);

        const spy = vi.spyOn(freezer, "deepFreeze");

        let committedType: any = false;
        let committedPayload: any = false;
        const commit = ({type, payload}: any) => {
            committedType = type;
            committedPayload = payload;
        };

        await api({commit, rootState} as any)
            .freezeResponse()
            .withSuccess("TEST_TYPE")
            .get("/baseline/");

        expect(committedType).toBe("TEST_TYPE");
        expect(Object.isFrozen(committedPayload)).toBe(true);
        expect(spy).toHaveBeenCalledWith(mockResponse);
    });

    it("does not deep freeze the response object if not requested", async () => {

        const fakeData = {name: "d1"};
        mockAxios.onGet(`/baseline/`)
            .reply(200, mockSuccess(fakeData));

        const spy = vi.spyOn(freezer, "deepFreeze");

        let committedType: any = false;
        let committedPayload: any = false;
        const commit = ({type, payload}: any) => {
            committedType = type;
            committedPayload = payload;
        };

        await api({commit, rootState} as any)
            .withSuccess("TEST_TYPE")
            .get("/baseline/");

        expect(committedType).toBe("TEST_TYPE");
        expect(Object.isFrozen(committedPayload)).toBe(false);
        expect(spy).not.toHaveBeenCalled();
    });

    it("throws error if API response is null", async () => {

        mockAxios.onGet(`/baseline/`)
            .reply(500);

        await expectCouldNotParseAPIResponseError();
    });

    it("throws error if API response status is missing", async () => {

        mockAxios.onGet(`/baseline/`)
            .reply(500, {data: {}, errors: []});

        await expectCouldNotParseAPIResponseError();
    });

    it("throws error if API response errors are missing", async () => {

        mockAxios.onGet(`/baseline/`)
            .reply(500, {data: {}, status: "failure"});

        await expectCouldNotParseAPIResponseError();
    });

    it("does nothing on error if ignoreErrors is true", async () => {

        mockAxios.onGet(`/baseline/`)
            .reply(500, mockFailure("some error message"));

        await api({commit: vi.fn(), rootState} as any)
            .withSuccess("whatever")
            .ignoreErrors()
            .get("/baseline/");

        expect((console.warn as Mock).mock.calls.length).toBe(0);
    });

    it("warns if error and success handlers are not set", async () => {

        mockAxios.onGet(`/baseline/`)
            .reply(200, mockSuccess(true));

        await api({commit: vi.fn(), rootState} as any)
            .get("/baseline/");

        const warnings = (console.warn as Mock).mock.calls;

        expect(warnings[0][0]).toBe("No error handler registered for request /baseline/.");
        expect(warnings[1][0]).toBe("No success handler registered for request /baseline/.");
    });

    it("passes language header on get", async () => {

        mockAxios.onGet(`/baseline/`)
            .reply(200, mockSuccess(true));

        await api({commit: vi.fn(), rootState} as any)
            .withSuccess("whatever")
            .ignoreErrors()
            .get("/baseline/");

        expect((mockAxios.history.get[0].headers as AxiosHeaders).toJSON()).toEqual({
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en"
        })
    });

    it("passes language header on post", async () => {

        mockAxios.onPost(`/baseline/`)
            .reply(200, mockSuccess(true));

        await api({commit: vi.fn(), rootState} as any)
            .withSuccess("whatever")
            .ignoreErrors()
            .postAndReturn("/baseline/");

        expect((mockAxios.history.post[0].headers as AxiosHeaders).toJSON()).toEqual({
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en",
            "Content-Type": "application/x-www-form-urlencoded"
        })
    });

    async function expectCouldNotParseAPIResponseError() {
        const commit = vi.fn();
        await api({commit, rootState} as any)
            .get("/baseline/");

        expect(commit.mock.calls.length).toBe(1);
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: `errors/ErrorAdded`,
            payload: {
                error: "MALFORMED_RESPONSE",
                detail: "Could not parse API response. Please contact support."
            }
        });
        expect(commit.mock.calls[0][1]).toStrictEqual({root: true});
    }

});
