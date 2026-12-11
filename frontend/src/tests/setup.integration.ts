import axios from 'axios';
import {Blob as NodeBlob} from "node:buffer";
import {integrationAppUrl} from "./integrationAppUrl";

axios.defaults.adapter = axios.getAdapter("http");

// The tests run in jsdom but send requests with axios's Node adapter (above). That adapter streams a Blob body, which
// jsdom's Blob cannot do, so the request fails. Use Node's own Blob, which can, as a browser's Blob does.
globalThis.Blob = NodeBlob as unknown as typeof Blob;

(global as any).appUrl = integrationAppUrl;
