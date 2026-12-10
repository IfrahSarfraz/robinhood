(() => {
  const TOKEN_KEY = "robinhood.access_token";
  const ROLE_KEY = "robinhood.role";
  const DONATION_KEY = "robinhood.donation_id";
  const INTAKE_KEY = "robinhood.intake";
  const token = () => sessionStorage.getItem(TOKEN_KEY);
  const role = () => sessionStorage.getItem(ROLE_KEY);
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

  function notice(message, isError = true) {
    let box = $("#apiNotice");
    if (!box) {
      box = document.createElement("div");
      box.id = "apiNotice";
      box.setAttribute("role", "status");
      box.className = "fixed bottom-4 left-1/2 z-50 w-[min(92vw,640px)] -translate-x-1/2 rounded-md border p-4 shadow-lg";
      document.body.append(box);
    }
    box.classList.remove("hidden", "bg-warning-bg", "border-soft-peach", "text-charcoal", "bg-success-bg", "border-soft-sage", "text-deep-forest");
    box.classList.add(...(isError
      ? ["bg-warning-bg", "border-soft-peach", "text-charcoal"]
      : ["bg-success-bg", "border-soft-sage", "text-deep-forest"]));
    box.textContent = message;
    window.clearTimeout(box.dismissTimer);
    box.dismissTimer = window.setTimeout(() => box.classList.add("hidden"), 7000);
  }

  async function api(path, options = {}) {
    const headers = new Headers(options.headers || {});
    if (options.body !== undefined) headers.set("Content-Type", "application/json");
    if (token()) headers.set("Authorization", `Bearer ${token()}`);
    const response = await fetch(path, { ...options, headers });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = Array.isArray(data.detail)
        ? data.detail.map((item) => item.msg).join("; ")
        : data.message || data.detail || data.error || `Request failed (${response.status}).`;
      throw new Error(String(detail));
    }
    return data;
  }

  function setSession(data) {
    sessionStorage.setItem(TOKEN_KEY, data.access_token);
    sessionStorage.setItem(ROLE_KEY, data.role);
  }

  function goToRoleHome() {
    window.location.assign(role() === "charity"
      ? "/charity-dashboard/CharityDashboard.html"
      : "/donor-dashboard/DonorDashboard.html");
  }

  function field(form, labelText) {
    const target = labelText.trim().toLowerCase();
    const label = $$("label", form).find((element) => {
      const caption = $("span", element)?.textContent.trim().toLowerCase();
      return caption === target || caption?.startsWith(`${target} `);
    });
    return label ? $("input, select, textarea", label) : null;
  }

  function makeInput(labelText, type = "text", required = false) {
    const label = document.createElement("label");
    label.className = "flex flex-col gap-1.5";
    const caption = document.createElement("span");
    caption.className = "font-body text-label-md text-charcoal";
    caption.textContent = labelText;
    const input = document.createElement("input");
    input.type = type;
    input.required = required;
    input.className = "min-h-[44px] px-3.5 rounded border border-border bg-white text-body-md text-charcoal";
    label.append(caption, input);
    return { label, input };
  }

  function categoryFromLabel(value) {
    const text = (value || "").toLowerCase();
    if (text.includes("food")) return "food";
    if (text.includes("cloth")) return "clothes";
    if (text.includes("book")) return "books";
    if (text.includes("ration")) return "ration";
    if (text.includes("qurbani")) return "qurbani";
    if (text.includes("essential")) return "essentials";
    return "other";
  }

  async function handleLogin(email, password) {
    try {
      const data = await api("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setSession(data);
      goToRoleHome();
    } catch (error) {
      notice(error.message);
    }
  }

  function setupAuthPage() {
    const loginForm = $("#loginForm");
    const registerForm = $("#registerForm");
    if (!loginForm || !registerForm) return;

    const loginEmail = $("input[type=email]", loginForm);
    const loginPassword = $("input[type=password]", loginForm);
    loginEmail.value = "";
    loginPassword.value = "";
    loginEmail.autocomplete = "username";
    loginPassword.autocomplete = "current-password";
    loginForm.addEventListener("submit", (event) => {
      event.preventDefault();
      handleLogin(loginEmail.value.trim(), loginPassword.value);
    });

    $$('a[href*="donor-dashboard"], a[href*="charity-dashboard"]', loginForm).forEach((link) => {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        const demoEmail = link.href.includes("charity-dashboard") ? "charity@demo" : "donor@demo";
        const demoPassword = window.prompt("Enter the demo password configured for this backend.");
        if (demoPassword) handleLogin(demoEmail, demoPassword);
      }, true);
    });

    const city = makeInput("City", "text", true);
    city.input.autocomplete = "address-level2";
    const coords = document.createElement("div");
    coords.className = "grid grid-cols-2 gap-3";
    const lat = makeInput("Latitude", "number");
    const lng = makeInput("Longitude", "number");
    lat.input.step = lng.input.step = "any";
    lat.input.placeholder = lng.input.placeholder = "Optional";
    coords.append(lat.label, lng.label);
    registerForm.insertBefore(city.label, $("#submitRegBtn", registerForm));
    registerForm.insertBefore(coords, $("#submitRegBtn", registerForm));

    const accepted = document.createElement("fieldset");
    accepted.id = "acceptedCategories";
    accepted.className = "hidden flex flex-wrap gap-3";
    const legend = document.createElement("legend");
    legend.className = "mb-2 font-body text-label-md text-charcoal";
    legend.textContent = "Donation categories your organisation accepts";
    accepted.append(legend);
    ["food", "clothes", "books", "essentials", "ration", "qurbani", "other"].forEach((category) => {
      const label = document.createElement("label");
      label.className = "inline-flex items-center gap-2 text-body-md";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.value = category;
      checkbox.className = "rounded";
      label.append(checkbox, document.createTextNode(category));
      accepted.append(label);
    });
    const charityFields = $("#charityFields");
    const orgType = document.createElement("select");
    orgType.className = "hidden";
    orgType.innerHTML = '<option value="charity">Charity</option>';
    registerForm.insertBefore(orgType, $("#submitRegBtn", registerForm));
    registerForm.insertBefore(accepted, $("#submitRegBtn", registerForm));

    let isCharity = false;
    const toggleRole = (charity) => {
      isCharity = charity;
      charityFields.classList.toggle("hidden", !charity);
      accepted.classList.toggle("hidden", !charity);
      typeDonor.classList.toggle("border-2", !charity);
      typeCharity.classList.toggle("border-2", charity);
    };
    const typeDonor = $("#typeDonor");
    const typeCharity = $("#typeCharity");
    typeDonor.addEventListener("click", () => toggleRole(false));
    typeCharity.addEventListener("click", () => toggleRole(true));

    $("#submitRegBtn").addEventListener("click", async (event) => {
      event.preventDefault();
      event.stopImmediatePropagation();
      const name = field(registerForm, "Full name")?.value.trim();
      const email = field(registerForm, "Email")?.value.trim();
      const passwords = $$('input[type="password"]', registerForm);
      if (!name || !email || !city.input.value.trim() || !passwords[0]?.value) {
        notice("Please complete your name, email, city, and password.");
        return;
      }
      if (passwords[0].value !== passwords[1]?.value) {
        notice("The passwords do not match.");
        return;
      }
      const payload = {
        role: isCharity ? "charity" : "donor",
        name,
        email,
        password: passwords[0].value,
        city: city.input.value.trim(),
        lat: lat.input.value ? Number(lat.input.value) : null,
        lng: lng.input.value ? Number(lng.input.value) : null,
      };
      if (isCharity) {
        const phone = field(registerForm, "Phone")?.value.trim();
        const address = field(registerForm, "Address")?.value.trim();
        const hours = field(registerForm, "Operating hours")?.value.trim();
        const capacity = field(registerForm, "Daily capacity")?.value;
        const orgName = field(registerForm, "Organization name")?.value.trim();
        payload.organization_name = orgName;
        payload.contact_person = name;
        payload.phone = phone;
        payload.address = address;
        payload.operating_hours = normalizeHours(hours);
        payload.daily_capacity = capacity ? Number(capacity) : null;
        payload.accepted_categories = $$('input[type="checkbox"]:checked', accepted).map((item) => item.value);
      }
      try {
        const data = await api("/api/auth/register", { method: "POST", body: JSON.stringify(payload) });
        setSession(data);
        if (data.verification_pending) notice(data.message || "Your charity is awaiting verification.", false);
        goToRoleHome();
      } catch (error) {
        notice(error.message);
      }
    }, true);
  }

  function normalizeHours(value) {
    if (!value) return value;
    const input = value.trim().replace(/[–—]/g, "-");
    if (/^(24\/7|(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)(?:-(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun))?\s+\d{2}:\d{2}-\d{2}:\d{2})$/i.test(input)) return input;
    const parts = input.match(/(\d{1,2}):(\d{2})\s*(AM|PM)\s*-\s*(\d{1,2}):(\d{2})\s*(AM|PM)/i);
    if (!parts) return input;
    const convert = (hour, minute, meridiem) => {
      let h = Number(hour) % 12;
      if (meridiem.toUpperCase() === "PM") h += 12;
      return `${String(h).padStart(2, "0")}:${minute}`;
    };
    return `${convert(parts[1], parts[2], parts[3])}-${convert(parts[4], parts[5], parts[6])}`;
  }

  function requireRole(expected) {
    if (!token() || role() !== expected) {
      window.location.replace("/auth/Auth.html");
      return false;
    }
    return true;
  }

  function readDonationId() {
    const value = new URLSearchParams(location.search).get("donation_id")
      || sessionStorage.getItem(DONATION_KEY);
    return value && /^\d+$/.test(value) ? value : null;
  }

  function addExtraInput(container, question) {
    const { id, question: labelText, type, options = [] } = question;
    const label = document.createElement("label");
    label.className = "flex flex-col gap-1.5";
    const caption = document.createElement("span");
    caption.className = "font-body text-label-md text-charcoal";
    caption.textContent = labelText || id.replaceAll("_", " ");
    const control = document.createElement(type === "boolean" ? "input" : type === "select" ? "select" : "input");
    control.dataset.detail = id;
    control.className = "min-h-[44px] px-3.5 rounded border border-border bg-white text-body-md text-charcoal";
    if (type === "boolean") {
      control.type = "checkbox";
      control.className = "rounded";
    } else if (type === "select") {
      control.required = true;
      const empty = document.createElement("option");
      empty.value = "";
      empty.textContent = "Choose one";
      control.append(empty);
      options.forEach((value) => {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = value.replaceAll("_", " ");
        control.append(option);
      });
    } else {
      control.type = type === "number" || type === "date" ? type : "text";
      control.required = true;
      if (type === "number") control.min = "0";
    }
    label.append(caption, control);
    container.append(label);
  }

  function setupDonationPage() {
    if (!location.pathname.includes("/create-donation/")) return;
    if (!requireRole("donor")) return;
    const analyze = $("#analyzeBtn");
    const text = $("#donationText");
    const review = $("#aiReviewFields");
    let recordedAudio = null;
    let mediaRecorder = null;
    let microphoneStream = null;
    let recordingTimer = null;
    const categorySelect = $("#aiReviewFields select");
    if (categorySelect) {
      categorySelect.replaceChildren();
      [
        ["cooked_food", "Cooked food"],
        ["packaged_food", "Packaged food"],
        ["clothes", "Clothing"],
        ["books", "Books"],
        ["essentials", "Essentials"],
        ["ration", "Ration"],
        ["qurbani", "Qurbani"],
        ["other", "Other"],
      ].forEach(([value, label], index) => {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = label;
        if (index === 0) option.selected = true;
        categorySelect.append(option);
      });
    }
    const extraFields = document.createElement("div");
    extraFields.id = "rhExtraFields";
    extraFields.className = "flex flex-col gap-3";
    review?.append(extraFields);

    const locationFields = document.createElement("div");
    locationFields.className = "grid grid-cols-2 gap-3";
    const lat = makeInput("Pickup latitude", "number", true);
    const lng = makeInput("Pickup longitude", "number", true);
    lat.input.step = lng.input.step = "any";
    locationFields.append(lat.label, lng.label);
    extraFields.append(locationFields);
    const geoButton = document.createElement("button");
    geoButton.type = "button";
    geoButton.className = "self-start rounded border border-border px-3 py-2 text-label-md";
    geoButton.textContent = "Use my current location";
    extraFields.append(geoButton);
    geoButton.addEventListener("click", () => {
      if (!navigator.geolocation) return notice("This browser does not support location access.");
      navigator.geolocation.getCurrentPosition(
        ({ coords }) => { lat.input.value = coords.latitude; lng.input.value = coords.longitude; },
        () => notice("Location was not shared. Enter the pickup coordinates to continue."),
        { enableHighAccuracy: false, timeout: 10000 },
      );
    });

    const questionFields = document.createElement("div");
    questionFields.className = "flex flex-col gap-3";
    extraFields.append(questionFields);

    const safety = document.createElement("fieldset");
    safety.id = "rhFoodConfirmations";
    safety.className = "hidden flex flex-col gap-2 rounded-md border border-soft-peach bg-warning-bg/70 p-4";
    const safetyLegend = document.createElement("legend");
    safetyLegend.textContent = "Food safety confirmations";
    safety.append(safetyLegend);
    [
      ["not_spoiled", "I confirm the food shows no signs of spoilage."],
      ["hygienic_handling", "I confirm it was prepared and stored hygienically."],
      ["ready_for_pickup", "I confirm it will be ready within the time window."],
    ].forEach(([key, textValue]) => {
      const label = document.createElement("label");
      label.className = "flex items-center gap-2 text-body-md";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.dataset.confirmation = key;
      checkbox.className = "rounded";
      label.append(checkbox, document.createTextNode(textValue));
      safety.append(label);
    });
    extraFields.append(safety);

    const addFoodQuestion = (question) => {
      if (question.id === "location" || question.id === "pickup_address") return;
      if (question.id === "not_spoiled" || question.id === "hygienic_handling" || question.id === "ready_for_pickup") return;
      if (!$(`[data-detail="${question.id}"]`, questionFields)) addExtraInput(questionFields, question);
    };

    const analyzeRequest = async () => {
      const photo = $("#photoUpload");
      if (!text?.value.trim() && !recordedAudio && !photo?.files?.length) return notice("Speak, describe, or add a photo of what you would like to donate.");
      const status = $("#aiStatusText");
      if (status) status.textContent = "Little John is analysing your description…";
      try {
        let audioBase64 = null;
        if (recordedAudio) {
          audioBase64 = await new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(String(reader.result).split(",")[1]);
            reader.onerror = () => reject(new Error("Could not read the voice recording."));
            reader.readAsDataURL(recordedAudio);
          });
        }
        let imageBase64 = null;
        if (photo?.files?.[0]) {
          imageBase64 = await new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(String(reader.result).split(",")[1]);
            reader.onerror = () => reject(new Error("Could not read the selected photo."));
            reader.readAsDataURL(photo.files[0]);
          });
        }
        const languageHint = /[\u0600-\u06FF]/.test(text.value)
          ? "ur"
          : $("#voiceLanguage")?.value === "ur-PK" ? "ur" : "en";
        const data = await api("/api/intake", {
          method: "POST",
          body: JSON.stringify({
            text: text.value.trim(),
            audio_base64: audioBase64,
            audio_mime_type: recordedAudio?.type || null,
            image_base64: imageBase64,
            language_hint: languageHint,
          }),
        });
        if (data.transcript) text.value = data.transcript;
        recordedAudio = null;
        sessionStorage.setItem(INTAKE_KEY, JSON.stringify(data));
        $("#aiLoading")?.classList.add("hidden");
        review?.classList.remove("hidden");
        questionFields.replaceChildren();
        data.food_safety_questions?.forEach(addFoodQuestion);
        const detectedCategory = data.intent === "food" && data.extraction?.food_type?.value === "packaged"
          ? "Packaged food"
          : ({ food: "Cooked food", clothes: "Clothing", books: "Books", essentials: "Essentials", ration: "Ration", qurbani: "Qurbani", other: "Other" }[data.intent]);
        if (detectedCategory && categorySelect) {
          const option = [...categorySelect.options].find((item) => item.textContent === detectedCategory);
          if (option) categorySelect.value = option.value;
        }
        const extractedQuantity = data.extraction?.quantity?.value;
        const quantityInput = $('#aiReviewFields input[type="number"]');
        if (extractedQuantity != null && quantityInput) quantityInput.value = extractedQuantity;
        const textInputs = $$('input[type="text"]', review);
        if (data.extraction?.unit?.value && textInputs[0]) textInputs[0].value = data.extraction.unit.value;
        if (data.extraction?.pickup_address?.value) {
          const address = $$("label", review).find((label) => label.textContent.includes("Pickup area"))?.querySelector("input");
          if (address) address.value = data.extraction.pickup_address.value;
        }
        const fieldQuestions = {
          clothes_condition: { id: "clothes_condition", type: "select", question: "Condition of the clothing", options: ["new", "good", "fair", "worn"] },
        };
        data.missing_fields?.forEach((name) => {
          if (fieldQuestions[name]) addFoodQuestion(fieldQuestions[name]);
        });
        safety.classList.toggle("hidden", data.intent !== "food");
        if (status) status.textContent = `Review the extracted details before continuing (${data.ai_mode}).`;
        if (data.missing_fields?.length) notice(`Please complete the requested details: ${data.missing_fields.join(", ")}.`);
        else notice("Description analysed. Review the details and confirm below.", false);
      } catch (error) {
        if (status) status.textContent = "Analysis could not be completed.";
        notice(error.message);
      }
    };
    analyze?.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopImmediatePropagation();
      analyzeRequest();
    }, true);

    $("#fillDemoBtn")?.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopImmediatePropagation();
      text.value = "I have 40 plates of freshly cooked biryani left from a wedding.";
    }, true);

    const photo = $("#photoUpload");
    photo?.addEventListener("change", () => {
      if (photo.files?.length) notice("Photo added. Gemini will review it with your description when you press Analyse.", false);
    });

    const confirmLink = $$("a").find((link) => link.textContent.includes("Confirm & View Charity Matches"));
    confirmLink?.addEventListener("click", async (event) => {
      event.preventDefault();
      event.stopImmediatePropagation();
      const raw = sessionStorage.getItem(INTAKE_KEY);
      if (!raw) return notice("Analyse your description first.");
      const intake = JSON.parse(raw);
      const categorySelect = $("#aiReviewFields select");
      const quantityInput = $('#aiReviewFields input[type="number"]');
      const textInputs = $$('input[type="text"]', review);
      const desc = text.value.trim();
      const category = categoryFromLabel(categorySelect?.selectedOptions?.[0]?.textContent || intake.intent);
      const quantity = Number(quantityInput?.value || intake.extraction?.quantity?.value);
      const unit = textInputs[0]?.value.trim() || intake.extraction?.unit?.value || "items";
      const details = Object.fromEntries(Object.entries(intake.extraction || {}).map(([key, item]) => [key, item.value]));
      $$("[data-detail]", extraFields).forEach((control) => {
        details[control.dataset.detail] = control.type === "checkbox" ? control.checked
          : control.type === "number" ? (control.value ? Number(control.value) : null) : control.value;
      });
      details.item_description = desc;
      details.quantity = quantity;
      details.unit = unit;
      const categoryForRequest = category === "food" ? "food" : category;
      const pickupInput = $$("label", review).find((label) => label.textContent.includes("Pickup area"))?.querySelector("input");
      const pickupAddress = pickupInput?.value.trim() || intake.extraction?.pickup_address?.value;
      const confirmations = Object.fromEntries($$("[data-confirmation]", safety).map((control) => [control.dataset.confirmation, control.checked]));
      const riskFlags = [...(intake.risk_flags || [])];
      if (details.is_leftover === true && !riskFlags.includes("leftover_from_plate")) riskFlags.push("leftover_from_plate");
      const body = {
        category: categoryForRequest,
        item_description: String(desc || "").slice(0, 300),
        quantity,
        unit: String(unit || "items"),
        urgency: categoryForRequest === "food" && details.food_type === "cooked" ? "high" : "normal",
        language: "en",
        perishable: categoryForRequest === "food" ? true : null,
        details,
        pickup_address: pickupAddress,
        lat: Number(lat.input.value),
        lng: Number(lng.input.value),
        city: details.city || null,
        confirmations,
        ai_risk_flags: riskFlags,
        ai_extracted_fields: Object.keys(intake.extraction || {}),
      };
      if (!body.item_description || body.item_description.length < 2 || !Number.isFinite(body.quantity) || body.quantity <= 0) {
        return notice("Enter a valid description and quantity.");
      }
      if (!body.pickup_address || body.pickup_address.length < 3 || !Number.isFinite(body.lat) || !Number.isFinite(body.lng)) {
        return notice("Enter the pickup address and share or enter the pickup coordinates.");
      }
      if (categoryForRequest === "food") {
        if (!details.food_type || (details.food_type === "cooked" && (details.prepared_hours_ago == null || !Number.isFinite(details.prepared_hours_ago) || !details.storage))) {
          return notice("Complete the food type, preparation time, and storage details.");
        }
        if (details.food_type === "packaged" && (!details.sealed || !details.expiry_date)) {
          return notice("Confirm that the packaging is sealed and enter its expiry date.");
        }
        if (Object.values(confirmations).some((checked) => !checked)) {
          return notice("All food safety confirmations are required.");
        }
      }
      try {
        const donation = await api("/api/donations", { method: "POST", body: JSON.stringify(body) });
        sessionStorage.setItem(DONATION_KEY, String(donation.id));
        window.location.assign(`/matching-results/MatchingResults.html?donation_id=${donation.id}`);
      } catch (error) {
        notice(error.message);
      }
    }, true);

    const voiceBtn = $("#voiceBtn");
    const voiceLabel = $("#voiceLabel");
    voiceBtn?.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopImmediatePropagation();
      if (mediaRecorder?.state === "recording") {
        mediaRecorder.stop();
        return;
      }
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
        return notice("This browser cannot record audio here. Use a recent Chrome or Edge browser and allow microphone access.");
      }
      navigator.mediaDevices.getUserMedia({ audio: true }).then((stream) => {
        microphoneStream = stream;
        const supportedTypes = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];
        const mimeType = supportedTypes.find((type) => MediaRecorder.isTypeSupported(type));
        mediaRecorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
        const chunks = [];
        mediaRecorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
        mediaRecorder.onerror = () => notice("Recording failed. Check the microphone and try again.");
        mediaRecorder.onstop = () => {
          clearTimeout(recordingTimer);
          microphoneStream?.getTracks().forEach((track) => track.stop());
          microphoneStream = null;
          recordedAudio = new Blob(chunks, { type: mediaRecorder.mimeType || "audio/webm" });
          mediaRecorder = null;
          voiceBtn.setAttribute("aria-pressed", "false");
          voiceLabel.textContent = "آواز ریکارڈ ہو گئی — دوبارہ ریکارڈ کرنے کے لیے دبائیں (Recorded)";
          notice("Voice recording ready. Press Analyse to transcribe it with Gemini.", false);
        }
        mediaRecorder.start();
        voiceBtn.setAttribute("aria-pressed", "true");
        voiceLabel.textContent = "سن رہا ہے… مکمل ہونے پر دوبارہ دبائیں (Listening…)";
        notice("Speak naturally in Urdu. Stop after you finish; recording is limited to 45 seconds.", false);
        recordingTimer = setTimeout(() => {
          if (mediaRecorder?.state === "recording") mediaRecorder.stop();
        }, 45_000);
      }).catch((error) => {
        notice(error.name === "NotAllowedError"
          ? "Allow microphone access in your browser, then try again."
          : "Could not open the microphone. Check that one is connected and try again.");
      });
    }, true);
  }

  function setupMatchesPage() {
    if (!location.pathname.includes("/matching-results/")) return;
    if (!requireRole("donor")) return;
    const donationId = readDonationId();
    const cardSection = $$("section").find((item) => item.querySelector(".choose-btn"));
    if (!donationId || !cardSection) return notice("Create a donation before opening match results.");
    const originalCards = $$(".choose-btn", cardSection).map((button) => button.closest("article")).filter(Boolean);
    originalCards.forEach((card) => card.remove());
    const banner = $("#selectionToast");

    api(`/api/donations/${donationId}/matches`).then((data) => {
      if (!data.matches.length) {
        const empty = document.createElement("p");
        empty.className = "rounded-md border border-border bg-white p-5 text-body-md";
        empty.textContent = data.empty_state || "No eligible organisations were found for this donation.";
        cardSection.append(empty);
        const searchBox = document.createElement("div");
        searchBox.className = "rounded-md border border-border bg-white p-5 flex flex-col gap-3";
        const searchTitle = document.createElement("h3");
        searchTitle.className = "font-body text-title-md text-charcoal";
        searchTitle.textContent = "Search for organisations online";
        const cityInput = document.createElement("input");
        cityInput.type = "text";
        cityInput.maxLength = 80;
        cityInput.placeholder = "Enter your city (for example, Islamabad)";
        cityInput.className = "min-h-[44px] rounded border border-border px-3";
        const searchButton = document.createElement("button");
        searchButton.type = "button";
        searchButton.className = "min-h-[44px] self-start rounded bg-forest-green px-5 py-2.5 text-label-lg text-white";
        searchButton.textContent = "Search with Gemini";
        const leadResults = document.createElement("div");
        leadResults.className = "flex flex-col gap-3";
        const disclaimer = document.createElement("p");
        disclaimer.className = "text-body-md text-secondary-text";
        disclaimer.textContent = "Gemini searches current web sources. Results are unverified leads; confirm an organisation before donating. They cannot receive platform matches until verified.";
        searchButton.addEventListener("click", async () => {
          if (!cityInput.value.trim()) return notice("Enter your city to search for nearby organisations.");
          searchButton.disabled = true;
          searchButton.textContent = "Searching…";
          try {
            const result = await api(`/api/donations/${donationId}/organisation-leads`, {
              method: "POST",
              body: JSON.stringify({ city: cityInput.value.trim(), limit: 5 }),
            });
            leadResults.replaceChildren();
            result.items.forEach((lead) => {
              const card = document.createElement("article");
              card.className = "rounded border border-border bg-warm-ivory p-4";
              const name = document.createElement("h4");
              name.className = "font-body text-title-md text-charcoal";
              name.textContent = lead.name;
              const summary = document.createElement("p");
              summary.className = "mt-2 text-body-md text-secondary-text";
              summary.textContent = lead.summary;
              const source = document.createElement("a");
              source.className = "mt-2 inline-block text-label-lg text-forest-green underline";
              source.href = lead.source_url;
              source.target = "_blank";
              source.rel = "noopener noreferrer";
              source.textContent = `Check source: ${lead.source_title}`;
              card.append(name, summary, source);
              leadResults.append(card);
            });
            if (!result.items.length) notice("Gemini found no sourced organisations for that search. Try another city or check again later.", false);
          } catch (error) {
            notice(error.message);
          } finally {
            searchButton.disabled = false;
            searchButton.textContent = "Search with Gemini";
          }
        });
        searchBox.append(searchTitle, cityInput, searchButton, disclaimer, leadResults);
        cardSection.append(searchBox);
        return;
      }
      data.matches.forEach((match) => {
        const org = match.organisation;
        const card = document.createElement("article");
        card.className = "bg-white rounded-lg border border-border p-6 flex flex-col gap-4";
        const heading = document.createElement("h3");
        heading.className = "font-body text-title-lg text-charcoal";
        heading.textContent = org.name;
        const meta = document.createElement("p");
        meta.className = "font-body text-body-md text-secondary-text";
        meta.textContent = [org.city, match.distance_km == null ? "" : `${match.distance_km} km away`, org.open_hours].filter(Boolean).join(" • ");
        const score = document.createElement("p");
        score.className = "font-body text-label-lg text-forest-green";
        score.textContent = `${match.score_percent}% compatibility`;
        const reason = document.createElement("p");
        reason.className = "font-body text-body-md text-secondary-text";
        reason.textContent = match.ai_reason || "Compatibility is based on the organisation's category, capacity, and distance.";
        const choose = document.createElement("button");
        choose.type = "button";
        choose.className = "choose-btn min-h-[44px] self-start rounded bg-forest-green px-5 py-2.5 text-label-lg text-white";
        choose.textContent = "Choose this charity";
        choose.addEventListener("click", async () => {
          choose.disabled = true;
          try {
            const result = await api(`/api/donations/${donationId}/select`, {
              method: "POST",
              body: JSON.stringify({ org_id: org.id, language: "en" }),
            });
            sessionStorage.setItem(DONATION_KEY, String(result.donation.id));
            $("#selectionText").textContent = `Request sent to ${org.name}. Status: awaiting acceptance.`;
            banner?.classList.remove("hidden");
            window.setTimeout(() => window.location.assign(`/donation-tracking/DonationTracking.html?donation_id=${donationId}`), 900);
          } catch (error) {
            choose.disabled = false;
            notice(error.message);
          }
        });
        card.append(heading, meta, score, reason, choose);
        cardSection.append(card);
      });
    }).catch((error) => notice(error.message));
  }

  async function setupDonorDashboard() {
    if (!location.pathname.includes("/donor-dashboard/") || !requireRole("donor")) return;
    try {
      const [stats, donations, me, donorProfile] = await Promise.all([
        api("/api/donor/stats"),
        api("/api/donations"),
        api("/api/auth/me"),
        api("/api/donor/profile"),
      ]);
      const name = me.user?.name;
      const nameNode = $("#donorHeaderName");
      if (nameNode && name) nameNode.textContent = name;
      const initials = name?.split(/\s+/).filter(Boolean).map((part) => part[0]).join("").slice(0, 2).toUpperCase();
      const avatar = $("#donorAvatar");
      if (avatar && initials) avatar.textContent = initials;
      const values = [stats.total_donations, stats.successful_matches, stats.items_redistributed, stats.organisations_reached];
      const statCards = $$(".grid > article", document.querySelector("main") || document).slice(0, 4);
      statCards.forEach((card, index) => {
        const metric = $("p", card);
        if (metric) metric.textContent = values[index] ?? 0;
      });
      const completionRate = stats.total_donations
        ? Math.round((stats.collected_donations / stats.total_donations) * 100)
        : 0;
      [
        "All donations submitted",
        `${completionRate}% collected`,
        "From completed donations",
        "Matched organizations",
      ].forEach((caption, index) => {
        const captions = $$("span", statCards[index]);
        if (captions.length > 1) captions[captions.length - 1].textContent = caption;
      });
      setupDonorProfileForm(donorProfile);
      const recent = donations.items || [];
      const oldCards = $$("main article").filter((card) => card.textContent.includes("servings") || card.textContent.includes("textbooks"));
      oldCards.forEach((card) => card.remove());
      const section = $$("main section").find((item) => item.textContent.includes("Active & Recent Donations"));
      if (section) {
        const list = document.createElement("div");
        list.className = "grid grid-cols-1 lg:grid-cols-2 gap-4";
        recent.slice(0, 6).forEach((donation) => {
          const item = document.createElement("article");
          item.className = "rounded-lg border border-border bg-white p-5";
          const title = document.createElement("h3");
          title.className = "font-body text-title-lg";
          title.textContent = `${donation.quantity} ${donation.unit} · ${donation.item_description}`;
          const status = document.createElement("p");
          status.className = "mt-2 text-body-md text-secondary-text";
          status.textContent = `Status: ${donation.status}`;
          item.append(title, status);
          const track = document.createElement("a");
          track.href = `/donation-tracking/DonationTracking.html?donation_id=${donation.id}`;
          track.className = "mt-3 inline-block text-label-lg text-forest-green";
          track.textContent = "View donation";
          item.append(track);
          list.append(item);
        });
        section.append(list);
      }
    } catch (error) {
      notice(error.message);
    }
  }

  function setupDonorProfileForm(data) {
    const form = $("#donorProfileForm");
    if (!form) return;
    const user = data.user;
    const profile = data.profile || {};
    const name = $('input[name="name"]', form);
    const email = $('input[name="email"]', form);
    const phone = $('input[name="phone"]', form);
    const city = $('input[name="city"]', form);
    const latitude = $('input[name="lat"]', form);
    const longitude = $('input[name="lng"]', form);
    name.value = user.name || "";
    email.value = user.email || "";
    phone.placeholder = user.phone ? `Current: ${user.phone} — leave blank to keep` : "Enter a phone number";
    city.value = profile.city || "";
    latitude.value = profile.default_lat ?? "";
    longitude.value = profile.default_lng ?? "";

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (Boolean(latitude.value.trim()) !== Boolean(longitude.value.trim())) {
        return notice("Enter both pickup coordinates, or clear both.");
      }
      const payload = {
        name: name.value.trim(),
        city: city.value.trim(),
        lat: latitude.value.trim() ? Number(latitude.value) : null,
        lng: longitude.value.trim() ? Number(longitude.value) : null,
      };
      if (phone.value.trim()) payload.phone = phone.value.trim();
      const save = $('button[type="submit"]', form);
      save.disabled = true;
      try {
        const updated = await api("/api/donor/profile", {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        name.value = updated.user.name;
        phone.value = "";
        phone.placeholder = updated.user.phone
          ? `Current: ${updated.user.phone} — leave blank to keep`
          : "Enter a phone number";
        city.value = updated.profile.city || "";
        latitude.value = updated.profile.default_lat ?? "";
        longitude.value = updated.profile.default_lng ?? "";
        const nameNode = $("#donorHeaderName");
        if (nameNode) nameNode.textContent = updated.user.name;
        const initials = updated.user.name.split(/\s+/).filter(Boolean).map((part) => part[0]).join("").slice(0, 2).toUpperCase();
        if ($("#donorAvatar")) $("#donorAvatar").textContent = initials;
        notice("Profile saved.", false);
      } catch (error) {
        notice(error.message);
      } finally {
        save.disabled = false;
      }
    });
  }

  async function setupDonorDonationsPage() {
    if (!location.pathname.includes("/donor-donations/") || !requireRole("donor")) return;
    const list = $("#donationsList");
    const count = $("#donationCount");
    const filterNav = $("#donationFilters");
    if (!list || !filterNav) return;

    try {
      const data = await api("/api/donations?limit=100");
      const donations = data.items || [];
      let activeFilter = "all";

      function renderDonations() {
        const visible = donations.filter((donation) => {
          if (activeFilter === "active") return ["submitted", "charity_notified", "awaiting_acceptance", "pickup_confirmed"].includes(donation.status);
          if (activeFilter === "collected") return donation.status === "collected";
          if (activeFilter === "closed") return ["declined", "expired", "cancelled"].includes(donation.status);
          return true;
        });
        list.replaceChildren();
        if (count) count.textContent = `${visible.length} of ${donations.length} donation${donations.length === 1 ? "" : "s"}`;
        if (!visible.length) {
          const empty = document.createElement("p");
          empty.className = "col-span-full rounded-lg border border-border bg-white p-6 text-body-md text-secondary-text";
          empty.textContent = donations.length
            ? "There are no donations in this status."
            : "You have not made a donation yet. Your donations will appear here after you submit one.";
          list.append(empty);
          return;
        }

        visible.forEach((donation) => {
          const card = document.createElement("article");
          card.className = "flex flex-col gap-4 rounded-lg border border-border bg-white p-5";
          const top = document.createElement("div");
          top.className = "flex flex-wrap items-start justify-between gap-3";
          const heading = document.createElement("div");
          const title = document.createElement("h2");
          title.className = "font-headline text-headline-md text-charcoal";
          title.textContent = donation.item_description;
          const meta = document.createElement("p");
          meta.className = "mt-1 text-body-md text-secondary-text";
          meta.textContent = `${Number(donation.quantity).toLocaleString()} ${donation.unit} · ${donation.category}`;
          heading.append(title, meta);

          const badge = document.createElement("span");
          const isCollected = donation.status === "collected";
          badge.className = `rounded-full px-3 py-1 text-label-md ${isCollected ? "bg-success-bg text-deep-forest" : "bg-pale-sage text-deep-forest"}`;
          badge.textContent = donation.status.replaceAll("_", " ");
          top.append(heading, badge);

          const details = document.createElement("p");
          details.className = "text-body-md text-secondary-text";
          const created = new Date(donation.created_at);
          const date = Number.isNaN(created.getTime()) ? "" : created.toLocaleDateString();
          details.textContent = [donation.city, date && `Submitted ${date}`].filter(Boolean).join(" · ");

          const track = document.createElement("a");
          track.href = `/donation-tracking/DonationTracking.html?donation_id=${encodeURIComponent(donation.id)}`;
          track.className = "min-h-[44px] self-start rounded bg-forest-green px-4 py-2.5 text-label-lg text-white hover:bg-deep-forest";
          track.textContent = "View tracking";
          card.append(top, details, track);
          list.append(card);
        });
      }

      $$("button[data-filter]", filterNav).forEach((button) => {
        button.addEventListener("click", () => {
          activeFilter = button.dataset.filter;
          $$("button[data-filter]", filterNav).forEach((option) => {
            const selected = option === button;
            option.setAttribute("aria-pressed", String(selected));
            option.classList.toggle("bg-forest-green", selected);
            option.classList.toggle("text-white", selected);
            option.classList.toggle("border-forest-green", selected);
            option.classList.toggle("bg-white", !selected);
            option.classList.toggle("text-secondary-text", !selected);
            option.classList.toggle("border-border", !selected);
          });
          renderDonations();
        });
      });
      renderDonations();
    } catch (error) {
      notice(error.message);
      list.replaceChildren();
      const failed = document.createElement("p");
      failed.className = "col-span-full rounded-lg border border-border bg-white p-6 text-body-md text-secondary-text";
      failed.textContent = "Your donations could not be loaded. Please try again.";
      list.append(failed);
    }
  }

  async function setupTrackingPage() {
    if (!location.pathname.includes("/donation-tracking/") || !requireRole("donor")) return;
    const donationId = readDonationId();
    if (!donationId) return notice("Select a donation from your dashboard to view its tracking.");
    try {
      const donation = await api(`/api/donations/${donationId}`);
      const heading = $("main h1");
      if (heading) heading.textContent = `${donation.quantity} ${donation.unit} · ${donation.item_description}`;
      const status = $("#statusPill");
      if (status) status.textContent = donation.status.replaceAll("_", " ");
      const summaryOrg = $("#summaryOrg");
      if (summaryOrg) summaryOrg.textContent = donation.active_match?.organisation?.name || "Finding an organisation";
      const timeline = donation.timeline || [];
      const timelineList = $("main ol");
      if (timelineList) {
        timelineList.replaceChildren();
        timeline.forEach((event) => {
          const item = document.createElement("li");
          item.className = "flex items-start gap-4";
          const text = document.createElement("p");
          text.className = "font-body text-body-md text-charcoal";
          text.textContent = `${event.stage.replaceAll("_", " ")} — ${event.message}`;
          item.append(text);
          timelineList.append(item);
        });
      }
      const details = $$("main aside span");
      if (details[1]) details[1].textContent = donation.category;
      if (details[2]) details[2].textContent = `${donation.quantity} ${donation.unit}`;
    } catch (error) {
      notice(error.message);
    }
  }

  async function setupCharityDashboard() {
    if (!location.pathname.includes("/charity-dashboard/") || !requireRole("charity")) return;
    const incoming = $("#incoming");
    const pickups = $("#pickupsList");
    const history = $("#historyList");
    const profileSection = $("#profile");
    if (!incoming || !pickups || !history || !profileSection) return;

    function emptyMessage(container, message) {
      const empty = document.createElement("p");
      empty.className = "rounded-md border border-border bg-white p-5 text-body-md text-secondary-text";
      empty.textContent = message;
      container.append(empty);
    }

    function createRequestCard(item, kind) {
      const card = document.createElement("article");
      card.className = "rounded-lg border border-border bg-white p-5";
      const preview = document.createElement("div");
      preview.className = "flex flex-col gap-4 sm:flex-row";
      const image = document.createElement("img");
      image.className = "h-24 w-full shrink-0 rounded-md bg-pale-sage object-cover sm:w-28";
      image.src = item.category === "food"
        ? "/static/assets/food-donation.svg"
        : "/static/assets/community-impact.svg";
      image.alt = `${item.category} donation`;
      const description = document.createElement("div");
      description.className = "min-w-0 flex-1";
      const title = document.createElement("h3");
      title.className = "font-body text-title-lg text-charcoal";
      title.textContent = item.item_description;
      const summary = document.createElement("p");
      summary.className = "my-2 text-body-md text-secondary-text";
      summary.textContent = `${item.quantity} ${item.unit} · ${item.category} · ${item.distance_km ?? "—"} km away`;
      const state = document.createElement("p");
      state.className = "text-label-md text-forest-green";
      state.textContent = `Status: ${(item.donation_status || item.status || "requested").replaceAll("_", " ")}`;
      description.append(title, summary, state);
      preview.append(image, description);
      card.append(preview);

      if (item.pickup_details) {
        const details = document.createElement("p");
        details.className = "mt-3 rounded-md bg-success-bg p-3 text-body-md text-deep-forest";
        details.textContent = `Pickup: ${item.pickup_details.address} · ${item.pickup_details.donor_name} · ${item.pickup_details.donor_phone}`;
        card.append(details);
      } else if (item.city) {
        const city = document.createElement("p");
        city.className = "text-body-md text-secondary-text";
        city.textContent = item.city;
        card.append(city);
      }

      if (kind === "incoming") {
        const actions = document.createElement("div");
        actions.className = "mt-3 flex flex-wrap gap-3";
        [["Accept", "accept"], ["Decline", "decline"]].forEach(([caption, action]) => {
          const button = document.createElement("button");
          button.type = "button";
          button.className = action === "accept"
            ? "min-h-[44px] rounded bg-forest-green px-4 py-2 text-white"
            : "min-h-[44px] rounded border border-border bg-white px-4 py-2 text-charcoal";
          button.textContent = caption;
          button.addEventListener("click", async () => {
            button.disabled = true;
            try {
              await api(`/api/charity/requests/${item.match_id}/${action}`, {
                method: "POST",
                body: action === "decline" ? JSON.stringify({}) : undefined,
              });
              await loadDashboard();
              notice(`Donation request ${action}ed.`, false);
            } catch (error) {
              button.disabled = false;
              notice(error.message);
            }
          });
          actions.append(button);
        });
        card.append(actions);
      } else if (kind === "pickup") {
        const collected = document.createElement("button");
        collected.type = "button";
        collected.className = "mt-3 min-h-[44px] rounded bg-forest-green px-4 py-2 text-white";
        collected.textContent = "Mark as collected";
        collected.addEventListener("click", async () => {
          collected.disabled = true;
          try {
            await api(`/api/charity/requests/${item.match_id}/collected`, { method: "POST" });
            await loadDashboard();
            notice("Donation marked as collected.", false);
          } catch (error) {
            collected.disabled = false;
            notice(error.message);
          }
        });
        card.append(collected);
      }
      return card;
    }

    function renderRequests(container, items, kind, emptyText) {
      container.replaceChildren();
      if (!items.length) {
        emptyMessage(container, emptyText);
        return;
      }
      items.forEach((item) => container.append(createRequestCard(item, kind)));
    }

    function renderProfile(profile) {
      const header = profileSection.firstElementChild;
      profileSection.replaceChildren(header);
      const editor = document.createElement("form");
      editor.id = "profileEditor";
      editor.className = "flex flex-col gap-4";
      const orgName = document.createElement("p");
      orgName.className = "font-body text-title-md text-charcoal";
      orgName.textContent = profile.name;
      editor.append(orgName);

      const contact = makeInput("Contact person");
      contact.input.value = profile.contact_person || "";
      const address = makeInput("Pickup address");
      address.input.value = profile.address || "";
      const phone = makeInput("Phone number");
      phone.input.placeholder = "Leave blank to keep the current number";
      const hours = makeInput("Operating hours");
      hours.input.placeholder = "09:00-17:00 or 24/7";
      hours.input.value = profile.open_hours || "";
      const capacity = makeInput("Daily capacity", "number", true);
      capacity.input.min = "0.01";
      capacity.input.step = "any";
      capacity.input.value = profile.daily_capacity ?? "";
      const radius = makeInput("Service radius (km)", "number", true);
      radius.input.min = "0.01";
      radius.input.step = "any";
      radius.input.value = profile.service_radius_km ?? "";
      const latitude = makeInput("Latitude", "number");
      const longitude = makeInput("Longitude", "number");
      latitude.input.step = longitude.input.step = "any";
      latitude.input.value = profile.lat ?? "";
      longitude.input.value = profile.lng ?? "";

      const coordinates = document.createElement("div");
      coordinates.className = "grid grid-cols-2 gap-3";
      coordinates.append(latitude.label, longitude.label);
      const accepted = document.createElement("fieldset");
      accepted.className = "flex flex-wrap gap-3";
      const legend = document.createElement("legend");
      legend.className = "mb-2 font-body text-label-md text-charcoal";
      legend.textContent = "Accepted categories";
      accepted.append(legend);
      ["food", "clothes", "clothes_worn", "books", "essentials", "ration", "qurbani", "other"].forEach((category) => {
        const label = document.createElement("label");
        label.className = "inline-flex items-center gap-2 text-body-md";
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.value = category;
        checkbox.checked = (profile.accepts || []).includes(category);
        checkbox.className = "rounded";
        label.append(checkbox, document.createTextNode(category.replaceAll("_", " ")));
        accepted.append(label);
      });

      const pickupLabel = document.createElement("label");
      pickupLabel.className = "inline-flex items-center gap-2 text-body-md";
      const pickupAvailable = document.createElement("input");
      pickupAvailable.type = "checkbox";
      pickupAvailable.checked = Boolean(profile.pickup_available);
      pickupLabel.append(pickupAvailable, document.createTextNode("Pickup service available"));

      const save = document.createElement("button");
      save.type = "submit";
      save.className = "min-h-[44px] self-start rounded bg-forest-green px-5 py-2.5 text-label-lg text-white";
      save.textContent = "Save organisation profile";
      const hint = document.createElement("p");
      hint.className = "text-label-md text-secondary-text";
      hint.textContent = "Phone is masked by the API; leave it blank to keep the existing number.";
      editor.append(contact.label, address.label, phone.label, hours.label, capacity.label, radius.label, coordinates, accepted, pickupLabel, save, hint);
      editor.addEventListener("submit", async (event) => {
        event.preventDefault();
        const categories = $$('input[type="checkbox"]:checked', accepted).map((checkbox) => checkbox.value);
        if (!categories.length) return notice("Choose at least one accepted category.");
        if (Boolean(latitude.input.value) !== Boolean(longitude.input.value)) {
          return notice("Enter both coordinates, or leave both blank.");
        }
        const payload = {
          accepted_categories: categories,
          daily_capacity: Number(capacity.input.value),
          service_radius_km: Number(radius.input.value),
          pickup_available: pickupAvailable.checked,
          contact_person: contact.input.value.trim() || null,
          address: address.input.value.trim() || null,
          operating_hours: normalizeHours(hours.input.value.trim()) || null,
        };
        if (phone.input.value.trim()) payload.phone = phone.input.value.trim();
        if (latitude.input.value && longitude.input.value) {
          payload.lat = Number(latitude.input.value);
          payload.lng = Number(longitude.input.value);
        }
        save.disabled = true;
        try {
          await api("/api/charity/profile", { method: "PUT", body: JSON.stringify(payload) });
          await loadDashboard();
          notice("Organisation profile saved.", false);
        } catch (error) {
          save.disabled = false;
          notice(error.message);
        }
      });
      profileSection.append(editor);
    }

    async function loadDashboard() {
      try {
        const [overview, requests, activePickups, donationHistory, profile] = await Promise.all([
          api("/api/charity/overview"),
          api("/api/charity/requests"),
          api("/api/charity/pickups"),
          api("/api/charity/history"),
          api("/api/charity/profile"),
        ]);
        const heading = $("main h1");
        if (heading) heading.textContent = overview.organisation.name;
        const orgName = $$("header span").find((node) => node.textContent.trim() === "Community Care Centre");
        if (orgName) orgName.textContent = overview.organisation.name;
        const status = $("#verificationStatus");
        if (status) {
          status.textContent = overview.organisation.verification_status.replaceAll("_", " ");
          status.classList.toggle("bg-success-bg", !overview.verification_pending);
          status.classList.toggle("bg-warning-bg", overview.verification_pending);
        }
        const verificationBadge = $$("header span").find((node) =>
          ["Verified Organization", "Pending verification"].includes(node.textContent.trim()));
        if (verificationBadge) {
          verificationBadge.textContent = overview.verification_pending ? "Pending verification" : "Verified organisation";
          verificationBadge.classList.toggle("bg-success-bg", !overview.verification_pending);
          verificationBadge.classList.toggle("bg-warning-bg", overview.verification_pending);
        }
        const statCards = $$("article", $("main > section.grid"));
        const urgentRequests = requests.items.filter((item) => ["high", "critical"].includes(item.urgency)).length;
        [overview.incoming, overview.accepted, overview.pending_pickups,
          `${overview.available_capacity} / ${overview.daily_capacity}`].forEach((value, index) => {
          const metric = $("p", statCards[index]);
          if (metric) metric.textContent = value ?? 0;
        });
        [
          `${urgentRequests} urgent`,
          "All-time accepted requests",
          "Awaiting collection",
          "Available / daily capacity",
        ].forEach((caption, index) => {
          const captions = $$("span", statCards[index]);
          if (captions.length > 1) captions[captions.length - 1].textContent = caption;
        });
        const incomingCount = $("#incomingCount");
        if (incomingCount) incomingCount.textContent = requests.count;
        renderRequests(incoming, requests.items, "incoming", "There are no incoming donation requests right now.");
        renderRequests(pickups, activePickups.items, "pickup", "There are no active pickups.");
        renderRequests(history, donationHistory.items, "history", "No donation history yet.");
        renderProfile(profile);
      } catch (error) {
        notice(error.message);
      }
    }

    const originalProfileHeader = profileSection.firstElementChild;
    profileSection.replaceChildren(originalProfileHeader);
    loadDashboard();
  }

  async function setupImpactPage() {
    if (!location.pathname.includes("/impact/") && !location.pathname.includes("/landing/")) return;
    try {
      const donorView = role() === "donor" && Boolean(token());
      const nav = $('header nav[aria-label="Primary"]');
      if (donorView && nav) {
        nav.className = "flex flex-wrap items-center gap-4";
        const links = [
          ["Overview", "/donor-dashboard/DonorDashboard.html"],
          ["My Donations", "/donor-donations/DonorDonations.html"],
          ["Community Impact", "/impact/CommunityImpact.html"],
          ["My Profile", "/donor-dashboard/DonorDashboard.html#profile"],
        ];
        nav.replaceChildren();
        links.forEach(([label, href]) => {
          const link = document.createElement("a");
          link.href = href;
          link.className = "font-body text-label-lg text-charcoal hover:text-forest-green";
          link.textContent = label;
          if (label === "Community Impact") link.setAttribute("aria-current", "page");
          nav.append(link);
        });
        const login = $$("header a").find((link) => link.textContent.trim() === "Login");
        if (login) {
          login.href = "/donor-dashboard/DonorDashboard.html";
          login.textContent = "Donor Dashboard";
        }
      }

      const impact = await api("/api/impact");
      let donorStats = null;
      if (donorView) {
        try {
          donorStats = await api("/api/donor/stats");
        } catch (error) {
          notice(error.message);
        }
      }
      const metrics = [impact.completed_donations, impact.items_redistributed, impact.cities_reached, impact.verified_organisations];
      const scope = location.pathname.includes("/landing/") ? $("#impact") : $("main");
      const labels = ["Completed donations", "Items redistributed", "Communities reached", "Verified organisations"];
      $$("p.tabular-nums", scope || document).slice(0, metrics.length).forEach((node, index) => {
        if (metrics[index] !== undefined) node.textContent = Number(metrics[index]).toLocaleString();
        const label = $$("span, p:not(.tabular-nums)", node.parentElement).find((element) => element !== node);
        if (label) label.textContent = labels[index];
      });
      if (donorStats && !location.pathname.includes("/landing/")) {
        const main = $("main");
        if (main) {
          const personal = document.createElement("section");
          personal.className = "rounded-xl border border-soft-sage bg-white p-6 sm:p-8";
          const title = document.createElement("h2");
          title.className = "font-headline text-headline-md text-charcoal";
          title.textContent = "Your contribution";
          const subtitle = document.createElement("p");
          subtitle.className = "mt-1 text-body-md text-secondary-text";
          subtitle.textContent = "A personal view of the donations you have shared with your community.";
          const cards = document.createElement("div");
          cards.className = "mt-5 grid grid-cols-2 gap-3 md:grid-cols-4";
          [
            ["Donations made", donorStats.total_donations],
            ["Collected", donorStats.collected_donations],
            ["Items redistributed", donorStats.items_redistributed],
            ["Organisations reached", donorStats.organisations_reached],
          ].forEach(([label, value]) => {
            const card = document.createElement("article");
            card.className = "rounded-lg bg-warm-ivory p-4";
            const metric = document.createElement("p");
            metric.className = "font-headline text-headline-md text-forest-green tabular-nums";
            metric.textContent = Number(value || 0).toLocaleString();
            const caption = document.createElement("span");
            caption.className = "mt-1 block text-label-md text-secondary-text";
            caption.textContent = label;
            card.append(metric, caption);
            cards.append(card);
          });
          personal.append(title, subtitle, cards);
          main.insertBefore(personal, main.children[1] || null);
        }
      }
    } catch (error) {
      notice(error.message);
    }
  }

  async function setupModeIndicator() {
    try {
      const health = await api("/api/health");
      const label = health.demo_mode ? "Demo Mode" : "Live Mode";
      $$("body *").filter((element) => element.children.length === 0)
        .forEach((element) => {
          if (element.textContent.trim() === "Demo Mode") element.textContent = label;
          if (element.textContent.includes("Demo Mode")) {
            element.textContent = element.textContent.replace("Demo Mode", label);
          }
        });
    } catch (error) {
      notice(error.message);
    }
  }

  function setupLocalAssets() {
    $$('img[alt="Robin Hood logo"]').forEach((image) => {
      image.src = "/static/assets/robin-hood-mark.jpeg";
    });
    $$("img[alt]").forEach((image) => {
      const description = image.alt.toLowerCase();
      if (description.includes("biryani") || description.includes("freshly cooked")) {
        image.src = "/static/assets/food-donation.svg";
      } else if (description.includes("community members")) {
        image.src = "/static/assets/community-connection.svg";
      } else if (description.includes("community volunteers")) {
        image.src = "/static/assets/community-impact.svg";
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    setupLocalAssets();
    setupModeIndicator();
    setupAuthPage();
    setupDonationPage();
    setupMatchesPage();
    setupDonorDashboard();
    setupDonorDonationsPage();
    setupTrackingPage();
    setupCharityDashboard();
    setupImpactPage();
  });
})();
