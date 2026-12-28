// Built from web/*.ts by "npm run build": do not edit. Sources: 51eec80c64d30d7efeb555f2aff7746cefc59b2ce4cd606e49d3293b111060ea

// app.ts
var RECONNECT_MS = 2e3;
var status = document.querySelector("#status");
function show(text, connected) {
  status.textContent = text;
  status.classList.toggle("connected", connected);
}
function connect() {
  const socket = new WebSocket(`ws://${location.host}/ws`);
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.type === "hello") {
      show(`Connected (version ${message.version})`, true);
    } else if (message.type === "error") {
      console.error(message.message);
    }
  };
  socket.onclose = () => {
    show("Not connected. Start the app again with: interviewer serve", false);
    setTimeout(connect, RECONNECT_MS);
  };
}
connect();
