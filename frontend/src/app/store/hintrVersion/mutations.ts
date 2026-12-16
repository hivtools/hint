import type { MutationTree } from 'vuex';
import type { HintrVersionResponse } from '@/app/generated';
import type { PayloadWithType } from "@/app/types";
import type { HintrVersionState } from './hintrVersion';


export enum HintrVersionMutation {
    HintrVersionFetched = "HintrVersionFetched"
}

export const mutations: MutationTree<HintrVersionState> = {

    [HintrVersionMutation.HintrVersionFetched](state: HintrVersionState, action: PayloadWithType<HintrVersionResponse>) {
        state.hintrVersion = action.payload;
    }
};
