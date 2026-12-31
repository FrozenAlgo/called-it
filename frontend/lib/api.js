class ApiError extends Error {
  constructor(message, status = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function getApiBaseUrl() {
  const baseUrl = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
  if (!baseUrl) {
    throw new ApiError(
      "API configuration is missing. Set NEXT_PUBLIC_API_BASE_URL in frontend/.env.local and restart the development server.",
    );
  }

  return baseUrl.replace(/\/+$/, "");
}

async function request(path, options = {}) {
  const url = `${getApiBaseUrl()}${path}`;
  let response;

  try {
    response = await fetch(url, {
      ...options,
      headers: {
        Accept: "application/json",
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...options.headers,
      },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(
      "Could not reach the Called It API. Check that the backend is running and the API URL is correct.",
    );
  }

  const responseText = await response.text();
  let responseData = null;

  if (responseText) {
    try {
      responseData = JSON.parse(responseText);
    } catch {
      responseData = null;
    }
  }

  if (!response.ok) {
    const detail =
      typeof responseData?.detail === "string"
        ? responseData.detail
        : typeof responseData?.message === "string"
          ? responseData.message
          : `The API request failed with status ${response.status}.`;
    throw new ApiError(detail, response.status);
  }

  return responseData;
}

export function checkHealth() {
  return request("/health");
}

export function getPredictions() {
  return request("/predictions");
}

export function createPrediction(prediction) {
  return request("/predictions", {
    method: "POST",
    body: JSON.stringify(prediction),
  });
}

export function updatePredictionOutcome(id, outcome) {
  return request(`/predictions/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify({ outcome }),
  });
}

export function deletePrediction(id) {
  return request(`/predictions/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export function getStats() {
  return request("/stats");
}
