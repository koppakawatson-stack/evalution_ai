import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  stages: [
    { duration: "15s", target: 10 },
    { duration: "30s", target: 25 },
    { duration: "15s", target: 0 },
  ],
  thresholds: {
    http_req_duration: ["p(95)<500"],
    http_req_failed: ["rate<0.01"],
  },
};

const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8000";

export default function () {
  const healthRes = http.get(`${BASE_URL}/health`);
  check(healthRes, {
    "health status is 200": (r) => r.status === 200,
  });

  const tasksRes = http.get(`${BASE_URL}/api/v1/tasks`, {
    headers: { "X-Student-Id": "k6-load-student", "X-User-Role": "student" },
  });
  check(tasksRes, {
    "tasks endpoint status is 200": (r) => r.status === 200,
  });

  sleep(0.5);
}
