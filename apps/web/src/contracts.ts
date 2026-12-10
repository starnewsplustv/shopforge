// Validate edit operations at the browser boundary with the same JSON Schemas the API uses.
import Ajv2020 from "ajv/dist/2020";
import operationSchema from "../../../packages/contracts/schemas/operation.v1.json";
import previewRequestSchema from "../../../packages/contracts/schemas/preview_request.v1.json";

const ajv = new Ajv2020({ allErrors: true, strict: false });
ajv.addSchema(operationSchema as object);
export const validateOperation = ajv.getSchema(operationSchema.$id)!;
export const validatePreviewRequest = ajv.compile(previewRequestSchema as object);

export function operationErrors(op: unknown): string[] {
  return validateOperation(op) ? [] : (validateOperation.errors ?? []).map((e) => `${e.instancePath || "/"} ${e.message}`);
}
