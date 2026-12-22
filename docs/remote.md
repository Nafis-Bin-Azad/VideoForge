# Use VideoForge from another place

The studio runs on your PC, answers only on that PC (`127.0.0.1`) and **has no login**. Whoever reaches it can read, change and render every film. **Never open port 3000 or 8003 to the internet or your home network.** Do not add port forwarding in your router, and do not start the studio on `0.0.0.0`.

There are two safe ways to work from elsewhere:

| Situation | Use |
| --- | --- |
| An online assistant should write or improve a script | [File handoff](#file-handoff). Nothing to set up. |
| You or your own agent need the whole studio from another computer | [SSH bridge](#ssh-bridge). You set it up and switch it on yourself. |

## File handoff

Works with every assistant that can read and return a file: ChatGPT on the web, Muse, a cloud agent, or a person.

1. Open the film and go to **Script > Use any chat assistant**. Press **Download handoff**.
2. Give the file to the assistant. It contains the brief, instructions, the shape to fill in, and the current sources and script.
3. Save the answer as a JSON file and choose **Bring back result**.
4. Check the claims. The studio does not trust facts from another assistant.

Pictures, recordings, keys and other films are not in the file. Approved shots stay as they are. Agents on this computer can do the same with `export_handoff` and `import_handoff`. [Details](agents.md#file-handoff).

This way can change sources, characters and shots. It cannot draw, record or render. Start those steps on the PC afterwards.

### Muse

We know of no official Muse connector that reaches a program on your own PC. Use the file handoff. If a version of Muse can start a local MCP command on this computer, the [normal MCP setup](agents.md#connect) applies. We have not tested that.

## What the studio accepts

The studio checks each request, even when something forwards it. These results come from the current code:

| Request | Result |
| --- | --- |
| To `127.0.0.1` or `localhost`, on any port | Accepted |
| To the PC's network address or name, such as `192.168.1.5` or `my-pc.example.ts.net` | Refused, 403 "Local requests only" |
| Forwarded with the original outside name in `X-Forwarded-Host` | Refused, 403 |
| From a web page at `http://localhost:3000` or `http://127.0.0.1:3000` | Accepted |
| From a web page at any other address or port | Refused, 403 |

This check protects you from other websites. It is not a login.

## SSH bridge

SSH makes the studio appear as `localhost` on the other computer. It is encrypted and has its own sign-in, and the studio's check accepts it. It needs an SSH server on the PC, which is off in Windows by default. The owner decides whether to switch it on. An agent must not do that.

Recommended: put both computers in a private [Tailscale](https://tailscale.com) network, allow SSH only there, and sign in with a key instead of a password. Then no port is open to the internet.

1. On the PC, install **OpenSSH Server** in Windows under optional features and start it. Allow it in the firewall for the Tailscale network only.
2. On the other computer, keep this running. Use your own user name and PC name:

```powershell
ssh -N -L 3000:127.0.0.1:3000 -L 8003:127.0.0.1:8003 user@my-pc
```

3. Open `http://localhost:3000/studio` there. **Keep the number 3000.** With another number the page opens but its requests are refused.
4. Close the window to close the bridge.

An agent on the other computer can use `http://127.0.0.1:8003/api/studio` through the same bridge, or run the MCP server over SSH:

```powershell
claude mcp add --transport stdio videoforge -- ssh user@my-pc C:\path\to\VideoForge\videoforge.cmd mcp
```

The studio must already be running on the PC. The request checks above were tested. The full bridge with Tailscale and SSH was not tested for this guide, so try it once at home before you rely on it.

## What does not work today

- **Tailscale Serve, Cloudflare Tunnel, ngrok or a reverse proxy in their normal setup.** They pass on the outside name, and the studio refuses it.
- **Opening the PC's address from a phone or tablet.** The studio does not listen there.
- **Cloud agents with only an internet address.** There is no address to give them. Use the file handoff.

A proxy can be told to replace the outside name with `localhost`. That removes the studio's only protection. Then the sign-in of the proxy is the only thing between the internet and your films. We do not support or recommend it. If you do it anyway, put a real sign-in for named people in front, never a secret address alone.

A direct connection for phones or cloud agents would first need a login inside VideoForge. That does not exist yet.
