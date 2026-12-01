import {actions} from "../../app/store/baseline/actions";
import {closeVersion, login, openVersion} from "./integrationTest";
import {getFormData} from "./helpers";
import {BaselineMutation} from "../../app/store/baseline/mutations";

describe("hintr translations", () => {

    // A tab sends its files to the version it has open
    beforeAll(async () => {
        await login();
        await openVersion();
    });

    afterAll(() => closeVersion());

    it("can get error message back in french", async () => {
        const commit = vi.fn();
        const dispatch = vi.fn();
        const rootState = {language: "fr"};

        const state = {country: "Malawi"} as any;
        const formData = getFormData("malawi.geojson");

        await actions.uploadPJNZ({commit, state, dispatch, rootState} as any, formData);

        expect(commit.mock.calls[4][0]["type"]).toBe(BaselineMutation.PJNZUploadError);
        expect(commit.mock.calls[4][0]["payload"]["detail"])
            .toBe("Le fichier doit être de type PJNZ, zip, mais il est du type geojson.");
    });
});