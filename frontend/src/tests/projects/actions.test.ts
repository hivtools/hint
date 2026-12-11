import {mockAxios, mockError, mockFailure, mockProjectsState, mockRootState, mockSuccess} from "../mocks";
import {actions} from "@/app/store/projects/actions";
import {ProjectsMutations} from "@/app/store/projects/mutations";
import {RootMutation} from "@/app/store/root/mutations";
import {ErrorsMutation} from "@/app/store/errors/mutations";
import type {Project} from "@/app/types";
import {serialiseState, sessionStorageManager} from "@/app/sessionStorageManager";
import type {Mock} from "vitest";
import {flushPromises} from "@vue/test-utils";

// The state is uploaded as a JSON Blob
const postedState = async (index: number) => JSON.parse(await (mockAxios.history.post[index].data as Blob).text());

describe("Projects actions", () => {
    beforeEach(() => {
        mockAxios.reset();
        sessionStorage.clear();
        // stop apiService logging to console
        console.log = vi.fn();
        console.info = vi.fn();
    });

    afterEach(() => {
        (console.log as Mock).mockClear();
        (console.info as Mock).mockClear();
    });

    beforeAll(() => {
        vi.useFakeTimers();
    })

    afterAll(() => {
        vi.useRealTimers();
    })

    const rootState = mockRootState();

    const mockProject: Project = {
        id: 1,
        name: "testProject",
        versions: [{id: "version-id", created: "", updated: "", note: "version note", versionNumber: 1}]
    };

    it("updates CloningProject on successful clone", async () => {
        const commit = vi.fn();
        mockAxios.onPost(`/project/123/clone`)
            .reply(200, mockSuccess(null));

        await actions.cloneProject({rootState, commit} as any, {projectId: 123, emails: ["a@b.com", "c@d.com"]});
        expect(JSON.parse(mockAxios.history.post[0].data)).toEqual({emails: ["a@b.com", "c@d.com"]});
        expect(commit.mock.calls[1][0]).toEqual({
            type: ProjectsMutations.CloningProject,
            payload: null
        });
    });

    it("sets CloneProjectError on failed clone", async () => {
        const commit = vi.fn();
        mockAxios.onPost(`/project/123/clone`)
            .reply(500, mockFailure("error"));

        await actions.cloneProject({rootState, commit} as any, {projectId: 123, emails: []});
        expect(commit.mock.calls[1][0]).toEqual({
            type: ProjectsMutations.CloneProjectError,
            payload: mockError("error")
        });
    });

    it("userExists returns true if user exists", async () => {
        mockAxios.onGet(`/user/test.user@example.com/exists`)
            .reply(200, mockSuccess(true));

        const result = await actions.userExists({rootState} as any, "test.user@example.com");
        expect(result).toBe(true);
    });

    it("userExists returns false if user does not exist", async () => {
        mockAxios.onGet(`/user/test.user@example.com/exists`)
            .reply(200, mockSuccess(false));

        const result = await actions.userExists({rootState} as any, "test.user@example.com");
        expect(result).toBe(false);
    });

    it("userExists returns false if call fails", async () => {
        mockAxios.onGet(`/user/test.user@example.com/exists`)
            .reply(400, mockError("whatever"));

        const result = await actions.userExists({rootState} as any, "test.user@example.com");
        expect(result).toBe(false);
    });

    it("createProject posts to new project endpoint and sets error on unsuccessful response", async () => {
        mockAxios.onPost(`/project`)
            .reply(500, mockFailure("TestError"));

        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = mockProjectsState({error: "TEST ERROR" as any});

        actions.createProject({commit, dispatch, state, rootState} as any, {name: "newProject"});
        await flushPromises();
        expect(dispatch).toHaveBeenCalledTimes(1)
        expect(commit.mock.calls[0][0]).toStrictEqual({type: "downloadResults/ResetIds"});
        expect(commit.mock.calls[1][0]).toStrictEqual({type: "modelCalibrate/ResetIds"});
        expect(commit.mock.calls[2][0]).toStrictEqual({type: "modelRun/ResetIds"});
        expect(commit.mock.calls[3][0]).toStrictEqual({type: ProjectsMutations.SetLoading, payload: true});

        const expectedError = {error: "OTHER_ERROR", detail: "TestError"};
        expect(commit.mock.calls[4][0]).toStrictEqual({
            type: ProjectsMutations.ProjectError,
            payload: expectedError
        });
    });

    it("createProject posts to new project endpoint and resets project with root on successful response", async () => {
        mockAxios.onPost(`/project`)
            .reply(200, mockSuccess("TestProject"));

        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = mockProjectsState();

        actions.createProject({commit, dispatch, state, rootState} as any, {name: "newProject"});
        await flushPromises();
        expect(dispatch).toHaveBeenCalledTimes(1)
        expect(commit.mock.calls[0][0]).toStrictEqual({type: "downloadResults/ResetIds"});
        expect(commit.mock.calls[1][0]).toStrictEqual({type: "modelCalibrate/ResetIds"});
        expect(commit.mock.calls[2][0]).toStrictEqual({type: "modelRun/ResetIds"});
        expect(commit.mock.calls[3][0]).toStrictEqual({type: ProjectsMutations.SetLoading, payload: true});

        const posted = mockAxios.history.post[0].data;
        expect(JSON.parse(posted)).toEqual({name: "newProject"});
        expect(commit.mock.calls[4][0]).toStrictEqual({type: RootMutation.SetProject, payload: "TestProject"});
        expect(commit.mock.calls[4][1]).toStrictEqual({root: true});
    });

    it("gets projects and commits mutation on successful response", async () => {
        const testProjects = [{id: 1, name: "v1", versions: []}];
        mockAxios.onGet("/projects/")
            .reply(200, mockSuccess(testProjects));

        const commit = vi.fn();
        const state = mockProjectsState();

        actions.getProjects({commit, state, rootState} as any);
        await flushPromises();
        expect(commit.mock.calls[0][0]).toStrictEqual({type: ProjectsMutations.SetLoading, payload: true});
        expect(commit.mock.calls[1][0]).toStrictEqual({
            type: ProjectsMutations.SetPreviousProjects,
            payload: testProjects
        });
    });

    it("gets current project and commits mutation on successful response", async () => {
        const testProjects = [{id: 1, name: "v1", versions: []}];
        mockAxios.onGet("/project/current")
            .reply(200, mockSuccess(testProjects));

        const commit = vi.fn();
        const state = mockProjectsState();
        const rootGetters = {isGuest: false}
        sessionStorageManager.saveVersionId("version-id");

        actions.getCurrentProject({commit, state, rootState, rootGetters} as any);
        await flushPromises();
        expect(mockAxios.history.get[0].headers!["X-Version-Id"]).toBe("version-id");
        expect(commit.mock.calls[0][0]).toStrictEqual({type: ProjectsMutations.SetLoading, payload: true});
        expect(commit.mock.calls[1][0]).toStrictEqual({
            type: ProjectsMutations.SetCurrentProject,
            payload: testProjects
        });
        expect(commit.mock.calls[2][0]).toStrictEqual({type: ProjectsMutations.SetLoading, payload: false});
    });

    it("if current version, createProject uploads current version before post to new project endpoint", async () => {
        mockAxios.onPost(`/project`)
            .reply(200, mockSuccess("TestProject"));
        mockAxios.onPost("/project/1/version/version-id/state")
            .reply(200, mockSuccess("ok"));

        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = mockProjectsState({
            currentProject: mockProject,
            currentVersion: mockProject.versions[0],
            versionUploadInProgress: true
        });

        const rootState = mockRootState({
            projects: state
        });

        actions.createProject({commit, dispatch, state, rootState} as any, {name: "newProject"});
        await flushPromises();
        expect(dispatch).toHaveBeenCalledTimes(1)
        expect(mockAxios.history.post.length).toBe(2);
        expect(mockAxios.history.post[0].url).toBe("/project/1/version/version-id/state");
        expect(mockAxios.history.post[1].url).toBe("/project");
    });

    it("gets projects and sets error on unsuccessful response", async () => {
        mockAxios.onGet("/projects/")
            .reply(500, mockFailure("TestError"));

        const commit = vi.fn();
        const state = mockProjectsState();

        actions.getProjects({commit, state, rootState} as any);
        await flushPromises();
        expect(commit.mock.calls[0][0]).toStrictEqual({type: ProjectsMutations.SetLoading, payload: true});
        const expectedError = {error: "OTHER_ERROR", detail: "TestError"};
        expect(commit.mock.calls[1][0]).toStrictEqual({
            type: ProjectsMutations.ProjectError,
            payload: expectedError
        });
    });

    it("gets current project and sets error on unsuccessful response", async () => {
        mockAxios.onGet("/project/current")
            .reply(500, mockFailure("TestError"));

        const commit = vi.fn();
        const state = mockProjectsState();
        const rootGetters = {isGuest: false}
        sessionStorageManager.saveVersionId("version-id");

        actions.getCurrentProject({commit, state, rootState, rootGetters} as any);
        await flushPromises();
        expect(commit.mock.calls[0][0]).toStrictEqual({type: ProjectsMutations.SetLoading, payload: true});
        const expectedError = {error: "OTHER_ERROR", detail: "TestError"};
        expect(commit.mock.calls[1][0]).toStrictEqual({
            type: ProjectsMutations.ProjectError,
            payload: expectedError
        });
        expect(commit.mock.calls[2][0]).toStrictEqual({type: ProjectsMutations.SetLoading, payload: false});
    });

    it("gets no current project, without asking the server, if the tab has no version open", async () => {
        const commit = vi.fn();
        const state = mockProjectsState();
        const rootGetters = {isGuest: false}

        await actions.getCurrentProject({commit, state, rootState, rootGetters} as any);

        expect(mockAxios.history.get.length).toBe(0);
        expect(commit.mock.calls[0][0]).toStrictEqual({type: ProjectsMutations.SetLoading, payload: true});
        expect(commit.mock.calls[1][0]).toStrictEqual({
            type: ProjectsMutations.SetCurrentProject,
            payload: {project: null, version: null}
        });
        expect(commit.mock.calls[2][0]).toStrictEqual({type: ProjectsMutations.SetLoading, payload: false});
    });

    it("does not get current project for a guest", async () => {
        const commit = vi.fn();
        const rootGetters = {isGuest: true}
        sessionStorageManager.saveVersionId("version-id");

        await actions.getCurrentProject({commit, state: mockProjectsState(), rootState, rootGetters} as any);

        expect(mockAxios.history.get.length).toBe(0);
        expect(commit.mock.calls.length).toBe(0);
    });

    it("ensureGuestVersion asks the server for a version for a guest tab and keeps it in the tab", async () => {
        mockAxios.onPost("/guest/version")
            .reply(200, mockSuccess({id: "guest-version", created: "", updated: "", versionNumber: 1}));
        const rootGetters = {isGuest: true}

        await actions.ensureGuestVersion({commit: vi.fn(), rootState, rootGetters} as any);

        expect(mockAxios.history.post.length).toBe(1);
        expect(sessionStorageManager.getVersionId()).toBe("guest-version");
    });

    it("ensureGuestVersion does nothing if the guest tab already has a version", async () => {
        sessionStorageManager.saveVersionId("existing-version");
        const rootGetters = {isGuest: true}

        await actions.ensureGuestVersion({commit: vi.fn(), rootState, rootGetters} as any);

        expect(mockAxios.history.post.length).toBe(0);
        expect(sessionStorageManager.getVersionId()).toBe("existing-version");
    });

    it("ensureGuestVersion does nothing for a logged in user", async () => {
        const rootGetters = {isGuest: false}

        await actions.ensureGuestVersion({commit: vi.fn(), rootState, rootGetters} as any);

        expect(mockAxios.history.post.length).toBe(0);
        expect(sessionStorageManager.getVersionId()).toBe(null);
    });

    it("ensureGuestVersion commits an error and leaves the tab without a version if the server refuses", async () => {
        mockAxios.onPost("/guest/version").reply(500, mockFailure("TestError"));
        const commit = vi.fn();
        const rootGetters = {isGuest: true}

        await actions.ensureGuestVersion({commit, rootState, rootGetters} as any);

        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: `errors/${ErrorsMutation.ErrorAdded}`,
            payload: {error: "OTHER_ERROR", detail: "TestError"}
        });
        expect(sessionStorageManager.getVersionId()).toBe(null);
    });

    it("queueVersionStateUpload does nothing if no current version", async () => {
        const commit = vi.fn();
        const state = mockProjectsState();

        actions.queueVersionStateUpload({commit, state, rootState} as any);
        vi.advanceTimersByTime(2000);
        await flushPromises();
        expect(commit.mock.calls.length).toBe(0);
        expect(mockAxios.history.post.length).toBe(0);
    });

    it("queued upload will not run while version upload is already in progress",  () => {
        const commit = vi.fn();
        const state = mockProjectsState({
            currentProject: mockProject,
            currentVersion: mockProject.versions[0],
            versionUploadInProgress: true
        });

        vi.useFakeTimers();
        vi.spyOn(window, "setInterval");

        actions.queueVersionStateUpload({commit, state, rootState} as any);

        expect(setInterval).toHaveBeenCalledTimes(1);

        vi.advanceTimersByTime(2001);

        expect(commit.mock.calls.length).toBe(2);
        expect(commit.mock.calls[0][0]).toStrictEqual(
            {type: ProjectsMutations.ClearQueuedVersionUpload});
        expect(commit.mock.calls[1][0]["type"]).toBe(ProjectsMutations.SetQueuedVersionUpload);
        expect(commit.mock.calls.length).toBe(2);
        expect(mockAxios.history.post.length).toBe(0);
    });

    it("queued upload will run if no version upload is in progress", async () => {
        const commit = vi.fn();
        const state = mockProjectsState({
            currentProject: mockProject,
            currentVersion: mockProject.versions[0],
            versionUploadInProgress: true
        });

        const rootState = mockRootState({
            projects: state
        });

        const url = "/project/1/version/version-id/state";
        mockAxios.onPost(url)
            .reply(200, mockSuccess("OK"));

        vi.spyOn(window, "setInterval");
        actions.queueVersionStateUpload({commit, state, rootState} as any);
        expect(setInterval).toHaveBeenCalledTimes(1);

        expect(commit.mock.calls.length).toBe(2);
        expect(commit.mock.calls[0][0]["type"]).toBe(ProjectsMutations.ClearQueuedVersionUpload);
        expect(commit.mock.calls[1][0]["type"]).toBe(ProjectsMutations.SetQueuedVersionUpload);

        // will not yet have run because versionUploadInProgress is true
        vi.advanceTimersByTime(2001);
        expect(commit.mock.calls.length).toBe(2);

        state.versionUploadInProgress = false;
        vi.advanceTimersByTime(2001);

        // now should have run
        expect(commit.mock.calls.length).toBe(4);
        expect(mockAxios.history.post.length).toBe(1);
        expect(commit.mock.calls[2][0]["type"]).toBe(ProjectsMutations.ClearQueuedVersionUpload);
        expect(commit.mock.calls[3][0]).toStrictEqual({
            type: ProjectsMutations.SetVersionUploadInProgress,
            payload: true
        });

        await flushPromises()
        expect(commit.mock.calls.length).toBe(6);
        expect(commit.mock.calls[4][0]).toStrictEqual({
            type: ProjectsMutations.VersionUploadSuccess,
            payload: "OK"
        });
        expect(commit.mock.calls[5][0]).toStrictEqual({
            type: ProjectsMutations.SetVersionUploadInProgress,
            payload: false
        });
        expect(mockAxios.history.post.length).toBe(1);
        expect(mockAxios.history.post[0].url).toBe(url);
        expect(await postedState(0)).toStrictEqual(serialiseState(rootState));
    });

    const uploadState = async (rootState: any) => {
        // The mock commit does not clear the queued interval, so clear timers here to run the upload once
        vi.clearAllTimers();
        const commit = vi.fn();
        actions.queueVersionStateUpload({commit, state: rootState.projects, rootState} as any);
        vi.advanceTimersByTime(2001);
        vi.clearAllTimers();
        await flushPromises();
    };

    const projectsStateWithVersion = (versionId = "version-id") => mockProjectsState({
        currentProject: mockProject,
        currentVersion: {...mockProject.versions[0], id: versionId},
        versionUploadInProgress: false
    });

    it("uploads the state as JSON", async () => {
        const rootState = mockRootState({projects: projectsStateWithVersion()});
        mockAxios.onPost("/project/1/version/version-id/state").reply(200, mockSuccess("OK"));

        await uploadState(rootState);

        expect(mockAxios.history.post.length).toBe(1);
        // A Blob, which axios sends as it is, labelled with the Blob's type
        expect(mockAxios.history.post[0].data).toBeInstanceOf(Blob);
        expect(mockAxios.history.post[0].headers!["Content-Type"]).toBe("application/json");
        expect(await postedState(0)).toStrictEqual(serialiseState(rootState));
    });

    it("does not upload a state that is unchanged since the last upload", async () => {
        const rootState = mockRootState({projects: projectsStateWithVersion()});
        mockAxios.onPost("/project/1/version/version-id/state").reply(200, mockSuccess("OK"));

        await uploadState(rootState);
        await uploadState(rootState);

        expect(mockAxios.history.post.length).toBe(1);
    });

    it("uploads a state that has changed since the last upload", async () => {
        const rootState = mockRootState({projects: projectsStateWithVersion()});
        mockAxios.onPost("/project/1/version/version-id/state").reply(200, mockSuccess("OK"));

        await uploadState(rootState);
        rootState.modelOptions.options = {area_scope: "MWI"} as any;
        await uploadState(rootState);

        expect(mockAxios.history.post.length).toBe(2);
        expect((await postedState(1)).modelOptions.options).toStrictEqual({area_scope: "MWI"});
    });

    it("uploads the same state again after a failed upload", async () => {
        const rootState = mockRootState({projects: projectsStateWithVersion()});
        const url = "/project/1/version/version-id/state";
        mockAxios.onPost(url).replyOnce(500, mockFailure("ERR"));
        mockAxios.onPost(url).reply(200, mockSuccess("OK"));

        await uploadState(rootState);
        await uploadState(rootState);
        await uploadState(rootState);

        // fails, then succeeds, then has nothing new to send
        expect(mockAxios.history.post.length).toBe(2);
        expect(await postedState(1)).toStrictEqual(await postedState(0));
    });

    it("uploads an unchanged state when the version has changed", async () => {
        const rootState = mockRootState({projects: projectsStateWithVersion()});
        mockAxios.onPost("/project/1/version/version-id/state").reply(200, mockSuccess("OK"));
        mockAxios.onPost("/project/1/version/other-version-id/state").reply(200, mockSuccess("OK"));

        await uploadState(rootState);
        rootState.projects.currentVersion = {...rootState.projects.currentVersion!, id: "other-version-id"};
        await uploadState(rootState);

        expect(mockAxios.history.post.length).toBe(2);
        expect(mockAxios.history.post[1].url).toBe("/project/1/version/other-version-id/state");
    });

    it("remembers the last upload per store, not across stores", async () => {
        mockAxios.onPost("/project/1/version/version-id/state").reply(200, mockSuccess("OK"));

        await uploadState(mockRootState({projects: projectsStateWithVersion()}));
        await uploadState(mockRootState({projects: projectsStateWithVersion()}));

        expect(mockAxios.history.post.length).toBe(2);
    });

    it("uploadVersionState commits ErrorAdded on error response and unsets in progress upload", async () => {
        const commit = vi.fn();
        const state = mockProjectsState({
            currentProject: mockProject,
            currentVersion: mockProject.versions[0],
            versionUploadInProgress: false
        });

        const rootState = mockRootState({
            projects: state
        });

        const url = "/project/1/version/version-id/state";
        mockAxios.onPost(url)
            .reply(500, mockFailure("ERR"));

        actions.queueVersionStateUpload({commit, state, rootState} as any);

        vi.advanceTimersByTime(2001);
        await flushPromises();
        expect(commit.mock.calls.length).toBe(6);
        expect(commit.mock.calls[4][0]["type"]).toBe("errors/ErrorAdded");
        expect(commit.mock.calls[5][0]).toStrictEqual({
            type: ProjectsMutations.SetVersionUploadInProgress,
            payload: false
        });
    });

    it("newVersion uploads current version state then requests new version, commits VersionCreated", async () => {
        const commit = vi.fn();
        const state = mockProjectsState({
            currentProject: mockProject,
            currentVersion: mockProject.versions[0]
        });

        const rootState = mockRootState({
            projects: state
        });

        const stateUrl = "/project/1/version/version-id/state";
        mockAxios.onPost(stateUrl)
            .reply(200, mockSuccess("OK"));

        const newVersion = {id: "new-version-id", note: "newVersionNote", created: "new time", updated: "new time"};
        const url = "project/1/version";
        mockAxios.onPost(url, {parent: "version-id", note: "newVersionNote"})
            .reply(200, mockSuccess(newVersion));

        await actions.newVersion({commit, state, rootState} as any, "newVersionNote");

        expect(mockAxios.history.post.length).toBe(2);

        expect(mockAxios.history.post[0].url).toBe(stateUrl);
        expect(await postedState(0)).toStrictEqual(serialiseState(rootState));

        expect(mockAxios.history.post[1].url).toBe(url);

        expect(commit.mock.calls.length).toBe(4);
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: ProjectsMutations.SetVersionUploadInProgress,
            payload: true
        });
        expect(commit.mock.calls[1][0]).toStrictEqual({
            type: ProjectsMutations.VersionUploadSuccess,
            payload: "OK"
        });
        expect(commit.mock.calls[2][0]).toStrictEqual({
            type: ProjectsMutations.SetVersionUploadInProgress,
            payload: false
        });
        expect(commit.mock.calls[3][0].type).toBe(ProjectsMutations.VersionCreated);
        expect(commit.mock.calls[3][0].payload).toStrictEqual(newVersion);
    });

    it("newVersion adds error on error response", async () => {
        const commit = vi.fn();
        const state = mockProjectsState({
            currentProject: mockProject,
            currentVersion: mockProject.versions[0]
        });

        const rootState = mockRootState({
            projects: state
        });

        const stateUrl = "/project/1/version/version-id/state";
        mockAxios.onPost(stateUrl)
            .reply(200, mockSuccess("OK"));

        const url = "project/1/version";
        mockAxios.onPost(url, {parent: "version-id", note: "versionNote"})
            .reply(500, mockFailure("TEST ERROR"));

        await actions.newVersion({commit, state, rootState} as any, "versionNote");

        expect(mockAxios.history.post.length).toBe(2);

        expect(commit.mock.calls.length).toBe(4);
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: ProjectsMutations.SetVersionUploadInProgress,
            payload: true
        });
        expect(commit.mock.calls[1][0]).toStrictEqual({
            type: ProjectsMutations.VersionUploadSuccess,
            payload: "OK"
        });
        expect(commit.mock.calls[2][0]).toStrictEqual({
            type: ProjectsMutations.SetVersionUploadInProgress,
            payload: false
        });
        expect(commit.mock.calls[3][0].type).toBe("errors/ErrorAdded");
        expect(commit.mock.calls[3][0].payload.detail).toStrictEqual("TEST ERROR");
        expect(commit.mock.calls[3][1]).toStrictEqual({root: true});
    });

    it("loadVersion fetches version details and invokes load state action", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = {error: null};
        const mockVersionDetails = {state: "{}", files: "files"};
        mockAxios.onGet("project/1/version/testVersion")
            .reply(200, mockSuccess(mockVersionDetails));

        actions.loadVersion({commit, dispatch, state, rootState} as any, {projectId: 1, versionId: "testVersion"});
        await flushPromises();
        expect(commit.mock.calls[0][0]).toStrictEqual({type: "downloadResults/ResetIds"});
        expect(commit.mock.calls[1][0]).toStrictEqual({type: ProjectsMutations.SetLoading, payload: true});
        expect(dispatch.mock.calls[0][0]).toBe("load/loadFromVersion");
        expect(dispatch.mock.calls[0][1]).toStrictEqual(mockVersionDetails);
        expect(dispatch.mock.calls[0][2]).toStrictEqual({root: true});
        // the files are attached to the version in the X-Version-Id header, so the tab must already be on it
        expect(sessionStorageManager.getVersionId()).toBe("testVersion");
    });

    it("loadVersion commits error if cannot fetch version details", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = {error: "test error"};
        mockAxios.onGet("project/1/version/testVersion")
            .reply(500, mockFailure("test error"));

        actions.loadVersion({commit, dispatch, state, rootState} as any, {projectId: 1, versionId: "testVersion"});
        await flushPromises();
        expect(commit.mock.calls[1][0]).toStrictEqual({type: ProjectsMutations.SetLoading, payload: true});
        const expectedError = {detail: "test error", error: "OTHER_ERROR"};
        expect(commit.mock.calls[2][0]).toStrictEqual({
            type: ProjectsMutations.ProjectError,
            payload: expectedError
        });
        expect(sessionStorageManager.getVersionId()).toBe(null);
    });

    it("deleteProject dispatches getProjects action", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = {};
        mockAxios.onDelete("project/1")
            .reply(200, mockSuccess("OK"));

        actions.deleteProject({commit, dispatch, state, rootState} as any, 1);
        await flushPromises();
        expect(dispatch.mock.calls[0][0]).toBe("getProjects");
        expect(commit.mock.calls.length).toBe(0);
    });

    it("deleteProject commits ProjectError on failure", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = {};
        mockAxios.onDelete("project/1")
            .reply(500, mockFailure("TEST ERROR"));
        actions.deleteProject({commit, dispatch, state, rootState} as any, 1);
        await flushPromises();
        const expectedError = {detail: "TEST ERROR", error: "OTHER_ERROR"};
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: ProjectsMutations.ProjectError,
            payload: expectedError
        });
    });

    it("deleteProject clears current version if it is being deleted", () => {
        const commit = vi.fn();
        const state = {currentVersion: {id: "testVersion"}, currentProject: {id: 1}};
        const dispatch = vi.fn();

        mockAxios.onDelete("project/1")
            .reply(200, mockSuccess("OK"));
        actions.deleteProject({commit, dispatch, state, rootState} as any, 1);
        expect(commit.mock.calls[0][0]).toStrictEqual({type: ProjectsMutations.ClearCurrentVersion});
    });

    it("deleteVersion dispatches getProjects action", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = {};
        mockAxios.onDelete("project/1/version/testVersion")
            .reply(200, mockSuccess("OK"));

        actions.deleteVersion({commit, dispatch, state, rootState} as any, {projectId: 1, versionId: "testVersion"});
        await flushPromises();
        expect(dispatch.mock.calls[0][0]).toBe("getProjects");
        expect(commit.mock.calls.length).toBe(0);
    });

    it("deleteVersion commits ProjectError on failure", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = {};
        mockAxios.onDelete("project/1/version/testVersion")
            .reply(500, mockFailure("TEST ERROR"));
        actions.deleteVersion({commit, dispatch, state, rootState} as any, {projectId: 1, versionId: "testVersion"});
        await flushPromises();
        const expectedError = {detail: "TEST ERROR", error: "OTHER_ERROR"};
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: ProjectsMutations.ProjectError,
            payload: expectedError
        });
    });

    it("deleteVersion clears current version if it is being deleted", () => {
        const commit = vi.fn();
        const state = {currentVersion: {id: "testVersion"}, currentProject: {id: 1}};
        const dispatch = vi.fn();

        mockAxios.onDelete("project/1")
            .reply(200, mockSuccess("OK"));
        actions.deleteVersion({commit, dispatch, state, rootState} as any, {projectId: 1, versionId: "testVersion"});
        expect(commit.mock.calls[0][0]).toStrictEqual({type: ProjectsMutations.ClearCurrentVersion});
    });

    it("promoteVersion creates new project containing replicated version", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = mockProjectsState({
            currentProject: mockProject,
            currentVersion: mockProject.versions[0]
        });

        const stateUrl = "/project/1/version/testVersion/promote";
        mockAxios.onPost(stateUrl, {name: "newProject", note: "test"})
            .reply(200, mockSuccess("OK"));

        const versionPayload = {
            version: {projectId: 1, versionId: "testVersion"},
            name: "newProject",
            note: "test"
        }
        actions.promoteVersion({commit, state, rootState, dispatch} as any, versionPayload);
        await flushPromises();
        const posted = mockAxios.history.post[0].data;
        expect(JSON.parse(posted)).toEqual({name: "newProject", note: "test"});

        expect(commit.mock.calls.length).toBe(0);
        expect(dispatch.mock.calls[0][0]).toBe("getProjects");
    });

    it("promoteVersion commits ErrorAdded on failure", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = {};
        mockAxios.onPost("project/1/version/testVersion/promote")
            .reply(500, mockFailure("TEST ERROR"));

        const versionPayload = {
            version: {projectId: 1, versionId: "testVersion"},
            name: "newProject",
            note: "new editable note"
        }
        actions.promoteVersion({commit, dispatch, state, rootState} as any, versionPayload);
        await flushPromises();
        const expectedError = {detail: "TEST ERROR", error: "OTHER_ERROR"};
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: `errors/${ErrorsMutation.ErrorAdded}`,
            payload: expectedError
        });
    });

    it("updateVersionNote action adds/edits a project's note", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const testProjects = [{id: 1, name: "v1", versions: []}];
        const state = mockProjectsState()

        const stateUrl = "/project/1/version/version-id/note";
        mockAxios.onPost(stateUrl, {note: "edit version note"})
            .reply(200, mockSuccess(testProjects));

        const versionPayload = {
            version: {projectId: mockProject.id, versionId: mockProject.versions[0].id},
            note: 'edit version note'
        };

        actions.updateVersionNote({commit, dispatch, state, rootState} as any, versionPayload);
        await flushPromises();
        const posted = mockAxios.history.post[0].data;
        expect(JSON.parse(posted)).toEqual({note: "edit version note"});
        expect(dispatch.mock.calls[0][0]).toBe("getProjects");
        expect(dispatch.mock.calls.length).toBe(1);
    });

    it("can update project notes", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const testProjects = [{id: 1, name: "v1", versions: []}];
        const state = mockProjectsState();

        const stateUrl = "project/1/note";
        mockAxios.onPost(stateUrl, {note: "test project note"})
            .reply(200, mockSuccess(testProjects));

        const projectPayload = {
            projectId: mockProject.id,
            note: "test project note"
        }
        actions.updateProjectNote({commit, dispatch, state, rootState} as any, projectPayload);
        await flushPromises();
        const posted = mockAxios.history.post[0].data;
        expect(JSON.parse(posted)).toEqual({note: "test project note"});
        expect(dispatch.mock.calls[0][0]).toBe("getProjects");
        expect(dispatch.mock.calls.length).toBe(1);
    });

    it("update project notes commits Project Error on failure", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = mockProjectsState({error: "TEST ERROR" as any});

        const stateUrl = "project/1/note";
        mockAxios.onPost(stateUrl, {note: "test project note"})
            .reply(500, mockFailure("TestError"));

        const projectPayload = {
            projectId: 1,
            note: "test project note"
        }
        actions.updateProjectNote({commit, dispatch, state, rootState} as any, projectPayload);
        await flushPromises();
        const expectedError = {error: "OTHER_ERROR", detail: "TestError"};
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: `errors/${ErrorsMutation.ErrorAdded}`,
            payload: expectedError
        });
    });

    it("update version notes commits Project Error on failure", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = mockProjectsState({error: "TEST ERROR" as any});

        const stateUrl = "/project/1/version/version-id/note";
        mockAxios.onPost(stateUrl, {note: "test version note"})
            .reply(500, mockFailure("TestError"));

        const versionPayload = {
            version: {projectId: mockProject.id, versionId: mockProject.versions[0].id},
            note: 'test version note'
        };

        actions.updateVersionNote({commit, dispatch, state, rootState} as any, versionPayload);
        await flushPromises();
        const expectedError = {error: "OTHER_ERROR", detail: "TestError"};
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: `errors/${ErrorsMutation.ErrorAdded}`,
            payload: expectedError
        });
    });

    it("renameProject changes a project's name", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = mockProjectsState({
            currentProject: mockProject,
            currentVersion: mockProject.versions[0]
        });

        const stateUrl = "/project/1/rename";
        mockAxios.onPost(stateUrl)
            .reply(200, mockSuccess("OK"));

        const projectPayload = {
            projectId: 1,
            name: "renamedProject",
            note: "test notes"
        }
        await actions.renameProject({commit, state, rootState, dispatch} as any, projectPayload);

        const posted = mockAxios.history.post[0].data;
        expect(JSON.parse(posted)).toEqual({name: "renamedProject", note: "test notes"});
        expect(commit.mock.calls.length).toBe(0);
        expect(dispatch.mock.calls[0][0]).toBe("getCurrentProject");
        expect(dispatch.mock.calls[1][0]).toBe("getProjects");
        expect(dispatch.mock.calls.length).toBe(2);
    });

    it("renameProject does not dispatch getCurrentProject if currentProject is not being renamed", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = mockProjectsState({
            currentProject: null,
            currentVersion: null
        });

        const stateUrl = "/project/1/rename";
        mockAxios.onPost(stateUrl, {name: "renamedProject"})
            .reply(200, mockSuccess("OK"));

        const projectPayload = {
            projectId: 1,
            name: "renamedProject"
        }
        actions.renameProject({commit, state, rootState, dispatch} as any, projectPayload);
        await flushPromises();
        const posted = mockAxios.history.post[0].data;
        expect(JSON.parse(posted)).toEqual({name: "renamedProject"});
        expect(dispatch.mock.calls[0][0]).toBe("getProjects");
        expect(dispatch.mock.calls.length).toBe(1);
    });

    it("renameProject commits ErrorAdded on failure", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const state = {};
        mockAxios.onPost("project/1/rename")
            .reply(500, mockFailure("TEST ERROR"));

        const projectPayload = {
            projectId: 1,
            name: "renamedProject"
        }
        actions.renameProject({commit, dispatch, state, rootState} as any, projectPayload);
        await flushPromises();
        const expectedError = {detail: "TEST ERROR", error: "OTHER_ERROR"};
        expect(commit.mock.calls[0][0]).toStrictEqual({
            type: `errors/${ErrorsMutation.ErrorAdded}`,
            payload: expectedError
        });
    });
});
