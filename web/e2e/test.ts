import { test as base, expect } from "@playwright/test";
import { ApiMock } from "./fixtures/api";

type Fixtures = {
  api: ApiMock;
};

export const test = base.extend<Fixtures>({
  api: [
    async ({ page }, use) => {
      const api = new ApiMock(page);
      await api.install();
      await use(api);
      api.assertAnswered();
    },
    { auto: true },
  ],
});

export { expect };
