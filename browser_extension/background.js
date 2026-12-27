let startTime = Date.now();

async function initializeStartTime() {
  const data = await chrome.storage.local.get(['startTime']);
  if (!data.startTime) {
    chrome.storage.local.set({ startTime });
  } else {
    startTime = data.startTime;
  }
}

initializeStartTime();

chrome.runtime.onStartup.addListener(function () {
  startTime = Date.now();
  chrome.storage.local.set({ startTime });

  // Clean up forwarded download IDs from the previous time because we don't need them anymore, obviously
  chrome.storage.local.get(null, (items) => {
    try {
      const keysToRemove = Object.keys(items || {}).filter(k => k.startsWith('forwarded:'));
      if (keysToRemove.length) {
        chrome.storage.local.remove(keysToRemove);
      }
    } catch (e) {
      // Ignore the errors here
    }
  });
});

chrome.runtime.onInstalled.addListener(function (details) {
  if (details.reason === 'install') {
    chrome.storage.sync.set({ enabled: true, cookieTransferFile: false, cookieTransferVideo: false });
  }
});

const aria2ProtocolAllowlist = new RegExp(/^(http|https|ftp|sftp):\/\//, 'i');
const downloadProcessing = new Set();

function makeDelay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function getDownloadItemById(id) {
  return new Promise((resolve) => {
    chrome.downloads.search({ id }, function (results) {
      resolve(results && results.length ? results[0] : null);
    });
  });
}

function getStorage(keys) {
  return new Promise((resolve) => {
    chrome.storage.sync.get(keys, resolve);
  });
}

async function processDownloadById(id, initialItem = null) {
  if (downloadProcessing.has(id)) {
    return;
  }

  downloadProcessing.add(id);
  try {
    let item = initialItem;

    if (!item) {
      item = await getDownloadItemById(id);
    }

    if (!item) {
      downloadProcessing.delete(id);
      return;
    }

    // Wait for totalBytes to be available to ensure we have full item details
    let retries = 0;
    const maxRetries = 5;
    while (item.totalBytes === -1 && retries < maxRetries) {
      const isTorrentFile = item.filename && item.filename.toLowerCase().endsWith(".torrent");
      if (isTorrentFile) break;

      await makeDelay(200);
      item = await getDownloadItemById(id);
      if (!item) break;
      retries++;
    }

    const data = await getStorage(["enabled", "downloadSize"]);
    const minSize = (data.downloadSize || 0) * 1048576;

    const isTorrentFile = item.filename && item.filename.toLowerCase().endsWith(".torrent");
    if (
      data.enabled && (
        (item.totalBytes !== -1 && item.totalBytes >= minSize) ||
        (item.totalBytes === -1) ||
        isTorrentFile
      )
    ) {
      await sendToVaria(item, "regular");
    }
  } catch (e) {
    console.error("Error processing download: ", e);
    downloadProcessing.delete(id);
  }
}

chrome.downloads.onCreated.addListener(function (downloadItem) {
  processDownloadById(downloadItem.id, downloadItem);
});

chrome.downloads.onChanged.addListener(function (downloadDelta) {
  if (downloadDelta.totalBytes || downloadDelta.state || downloadDelta.filename || downloadDelta.url) {
    processDownloadById(downloadDelta.id);
  }
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.type === 'VIDEO_BUTTON_CLICKED') {
    console.log('Video button clicked');
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      const currentTab = tabs[0];
      sendToVaria(currentTab.url, "video");
      console.log('Video sent: ' + currentTab.url);
    });
  }
});

function filterUrl(url) {
  return aria2ProtocolAllowlist.test(url);
}

async function sendJsonRpcRequest(body) {
  let errorMessage = null;
  for (const endpoint of aria2cAddresses) {
    try {
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: JSON.stringify(body)
      });

      if (!response.ok) {
        errorMessage = new Error(`HTTP ${response.status} - ${response.statusText}`);
        console.warn("aria2c RPC connection failed here: ", endpoint, errorMessage);
        continue;
      }

      const data = await response.json();
      return data;
    } catch (e) {
      errorMessage = e;
      console.warn("aria2c RPC connection failed here: ", endpoint, e);
    }
  }

  throw errorMessage || new Error("aria2c RPC request failed for all.");
}

async function sendToVaria(downloadItem, downloadType) {
  let downloadUrl;

  if (downloadType === "regular") {
    downloadUrl = downloadItem.url;
    chrome.downloads.cancel(downloadItem.id);
  } else if (downloadType === "video") {
    downloadUrl = downloadItem;
  }

  const cookies = await setCookiesString(downloadUrl, downloadType);

  if (downloadUrl && !filterUrl(downloadUrl)) {
    return;
  }

  const protocolUrl = "varia://download?" +
                      "url=" + encodeURIComponent(downloadUrl) +
                      "&type=" + downloadType +
                      "&cookies=" + encodeURIComponent(cookies);

  const tab = await chrome.tabs.create({ url: protocolUrl, active: false });

  // Give the browser a moment before closing the tab
  await new Promise(resolve => setTimeout(resolve, 500));
  await chrome.tabs.remove(tab.id);
  console.log("Triggered Varia via Custom Protocol: ", protocolUrl);
}

async function setCookiesString(downloadUrl, downloadType) {
  const data = await chrome.storage.sync.get(['cookieTransferFile', 'cookieTransferVideo']);

  if (downloadType === "regular") {
    if (!!data.cookieTransferFile) {
      return await getCookies(downloadUrl);
    }
  } else if (downloadType === "video") {
    if (!!data.cookieTransferVideo) {
      return await getCookies("");
    }
  }
  return "";
}

async function getCookies(downloadUrl) {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });

  if (!tab || !tab.url) {
    return "";
  }

  let urlObj;
  try {
    urlObj = (downloadUrl == "" || typeof downloadUrl === 'string')
      ? new URL(downloadUrl || tab.url)
      : downloadUrl;
  } catch (e) {
    return "";
  }

  const hostname = urlObj.hostname;

  // Get cookies for the exact hostname
  const specificCookies = await chrome.cookies.getAll({ domain: hostname });

  // Get cookies for the base domain (for example .youtube.com from www.youtube.com)
  const domainParts = hostname.split('.');
  let baseDomain = "";
  if (domainParts.length >= 2) {
    baseDomain = "." + domainParts.slice(-2).join('.');
  }

  let allCookies = [...specificCookies];
  if (baseDomain) {
    const baseCookies = await chrome.cookies.getAll({ domain: baseDomain });
    allCookies = allCookies.concat(baseCookies);
  }

  // Special case for YouTube: also grab from youtu.be
  if (hostname.includes("youtube.com") || hostname === "youtu.be") {
    const ytBeCookies = await chrome.cookies.getAll({ domain: "youtu.be" });
    const ytComCookies = await chrome.cookies.getAll({ domain: ".youtube.com" });
    allCookies = allCookies.concat(ytBeCookies, ytComCookies);
  }

  if (allCookies.length === 0) {
    return "";
  }

  // Remove duplicates
  const uniqueCookies = Array.from(new Map(allCookies.map(c => [`${c.name}|${c.domain}`, c])).values());

  const json = JSON.stringify(uniqueCookies);
  return btoa(json);
}
