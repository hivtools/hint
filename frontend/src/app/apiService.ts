import axios, {type AxiosError, type AxiosResponse} from "axios";
import {ErrorsMutation} from "./store/errors/mutations";
import type {Commit} from "vuex";
import {freezer, isHINTResponse} from "./utils";
import type {Error, Response} from "./generated";
import i18next from "i18next";
import type {GenericResponse, TranslatableState} from "./types";
import {sessionStorageManager} from "./sessionStorageManager";
import {goToPage, isLeavingPage} from "./leavePage";

declare let appUrl: string;

export interface ResponseWithType<T> extends GenericResponse<T> {
    data: T
}

export interface API<S, E> {

    withError: (type: E) => API<S, E>
    withSuccess: (type: S, root: boolean) => API<S, E>
    ignoreErrors: () => API<S, E>
    ignoreSuccess: () => API<S, E>

    postAndReturn<T>(url: string, data: any): Promise<void | ResponseWithType<T>>

    get<T>(url: string): Promise<void | ResponseWithType<T>>

    delete(url: string): Promise<void | true>
}

export class APIService<S extends string, E extends string> implements API<S, E> {

    private readonly _commit: Commit;
    private readonly _headers: any;

    constructor(context: APIContext) {
        this._commit = context.commit;
        this._headers = {"Accept-Language": context.rootState.language};
        const versionId = sessionStorageManager.getVersionId();
        if (versionId) {
            this._headers["X-Version-Id"] = versionId;
        }
    }

    // appUrl is set as a global in the integration tests, which call the app at its full address
    private readonly _baseUrl = typeof appUrl !== "undefined" ? appUrl : "";

    // The paths of the actions are relative ("project/...") or absolute ("/project/..."). With a base address, there is
    // exactly one "/" between it and the path: the API does not take "//project" as "/project".
    private _buildFullUrl = (url: string) => {
        if (!this._baseUrl) {
            return url;
        }
        return this._baseUrl.replace(/\/+$/, "") + "/" + url.replace(/^\/+/, "");
    };

    private _ignoreErrors = false;
    private _ignoreSuccess = false;
    private _freezeResponse = false;

    static getFirstErrorFromFailure = (failure: Response) => {
        if (failure.errors.length == 0) {
            return APIService.createError("apiMissingError");
        }
        return failure.errors[0];
    };

    static createError(detail: string) {
        return {
            error: "MALFORMED_RESPONSE",
            detail: i18next.t(detail)
        }
    }

    private _onError: ((failure: Response) => void) | null = null;

    private _onSuccess: ((success: Response) => void) | null = null;

    freezeResponse = () => {
        this._freezeResponse = true;
        return this;
    };

    withError = (type: E, root = false, payloadFunc?: (e: Error) => any) => {
        this._onError = (failure: Response) => {
            const error = APIService.getFirstErrorFromFailure(failure);
            this._commit({ type, payload: payloadFunc ? payloadFunc(error) : error }, { root });
        };
        return this;
    };

    ignoreErrors = () => {
        this._ignoreErrors = true;
        return this;
    };

    ignoreSuccess = () => {
        this._ignoreSuccess = true;
        return this;
    };

    withSuccess = (type: S, root = false, payloadFunc?: (data: any) => any) => {
        this._onSuccess = (data: any) => {
            this._commit({ type, payload: payloadFunc ? payloadFunc(data) : data }, { root });
        };
        return this;
    };

    private _handleAxiosResponse(promise: Promise<AxiosResponse>) {
        return promise.then((axiosResponse: AxiosResponse) => {
            const success = axiosResponse && axiosResponse.data;
            const finalResponse = this._freezeResponse ? freezer.deepFreeze(success) : success;
            const data = finalResponse.data;
            if (this._onSuccess) {
                this._onSuccess(data);
            }
            return finalResponse;
        }).catch((e: AxiosError) => {
            return this._handleError(e)
        });
    }

    private _handleError = (e: AxiosError) => {
        console.log(e.response && e.response.data || e);
        // The browser cancelled the request because the page is being left: there is nothing to tell the user
        if (!e.response && isLeavingPage()) {
            return
        }
        if (this._handleInvalidVersionError(e)) {
            return
        }
        if (this._ignoreErrors) {
            return
        }
        this._handle401Error(e)

        this._handleCommitError(e.response && e.response.data)
    };

    private _commitError = (error: Error) => {
        this._commit({type: `errors/${ErrorsMutation.ErrorAdded}`, payload: error}, {root: true});
    };

    private _verifyHandlers(url: string) {
        if (this._onError == null && !this._ignoreErrors) {
            console.warn(`No error handler registered for request ${url}.`)
        }
        if (this._onSuccess == null && !this._ignoreSuccess) {
            console.warn(`No success handler registered for request ${url}.`)
        }
    }

    async get<T>(url: string): Promise<void | ResponseWithType<T>> {
        this._verifyHandlers(url);
        const fullUrl = this._buildFullUrl(url);
        return this._handleAxiosResponse(axios.get(fullUrl, {headers: this._headers}));
    }

    // The tab's version is not one the user can use, e.g. a guest whose session has ended. Start again with nothing open
    private _handleInvalidVersionError = (e: AxiosError): boolean => {
        const errors = e.response && e.response.status == 403 && (e.response.data as any)?.errors;
        if (errors && errors.length > 0 && errors[0].error == "INVALID_VERSION") {
            sessionStorageManager.clear();
            goToPage("/");
            return true;
        }
        return false;
    }

    private _handle401Error = (e: AxiosError) => {
        if (e.response && e.response.status == 401) {

            const messenger = i18next.t("sessionExpiredLogin")

            const message = encodeURIComponent(messenger)

            goToPage("/login?error=SessionExpired&message=" + message)
        }
    }

    private _handleCommitError = (error: any) => {
        if (!isHINTResponse(error)) {
            this._commitError(APIService.createError("apiCouldNotParseError"));
        } else if (this._onError) {
            this._onError(error);
        } else {
            this._commitError(APIService.getFirstErrorFromFailure(error));
        }
    }

    async postAndReturn<T>(url: string, data?: any): Promise<void | ResponseWithType<T>> {
        this._verifyHandlers(url);
        const fullUrl = this._buildFullUrl(url);

        // this allows us to pass data of type FormData in both the browser and
        // in node for testing, using the "form-data" package in the latter case
        let headers = data && typeof data.getHeaders == "function" ?
            {...this._headers, ...data.getHeaders()}
            : this._headers;
        // A Blob is sent as it is, labelled with its own type. axios would otherwise label it as a form
        // (application/x-www-form-urlencoded), which it does for every POST body that is not FormData.
        if (data instanceof Blob && data.type) {
            headers = {...headers, "Content-Type": data.type};
        }

        return this._handleAxiosResponse(axios.post(fullUrl, data, {headers}));
    }

    async delete(url: string) {
        const fullUrl = this._buildFullUrl(url);
        return this._handleAxiosResponse(axios.delete(fullUrl, {headers: this._headers}));
    }

}

type APIContext = {
    commit: Commit,
    rootState: TranslatableState
}

export const api =
    <S extends string, E extends string>(context: APIContext) => new APIService<S, E>(context);
