# Changelog

## [2.10.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v2.9.0...zelqora-v2.10.0) (2027-01-02)


### Features

* **access:** give teams a role and the clusters it is for ([111f4c2](https://github.com/a1exxx779/saaS-future-project/commit/111f4c2b7c30fbb547379d857091b4ff7fff74b0))
* **access:** limit a member to chosen clusters ([11c509b](https://github.com/a1exxx779/saaS-future-project/commit/11c509ba3e583b188ea4124e99268b49cd5e8d5e))
* **agent:** report certificates that expire or couldn't be renewed ([6250cc7](https://github.com/a1exxx779/saaS-future-project/commit/6250cc7bc1f22b50892533e0fdc5712f635ce1f4))
* **agent:** report Services that lead to no ready pod ([b0286cb](https://github.com/a1exxx779/saaS-future-project/commit/b0286cba97cca2e13aba419626ccbb2c83d30c52))
* **agent:** report web addresses that lead to a missing Service ([a56ba5d](https://github.com/a1exxx779/saaS-future-project/commit/a56ba5d35e878701e4e622462864e41877b629c5))
* **api:** let an organization's own scripts read ZELQORA with a key ([8239af7](https://github.com/a1exxx779/saaS-future-project/commit/8239af745264b45033ef2c8017a2ff4b104f66b6))
* **copilot:** tell the AI the cause, the planned fix and the age of each report ([98b930f](https://github.com/a1exxx779/saaS-future-project/commit/98b930f2abfa1bbb151e124b12833a364f2c34e2))
* **costs:** name the apps that ask for too much, and propose a lower request ([b3a4511](https://github.com/a1exxx779/saaS-future-project/commit/b3a4511fe789a4b57c1b857ecebb7d3c770f741f))
* **diagnosis:** tell the AI what fails, with the agent's figures ([aecad2a](https://github.com/a1exxx779/saaS-future-project/commit/aecad2abddb994e09fdef6a9e2e6b66f06c22f78))
* remove the simulated terminal ([63eb62d](https://github.com/a1exxx779/saaS-future-project/commit/63eb62df7ed65246330bbc00adce41eb94147de9))
* **ui:** steam round the doors of the sign-in page ([7f9cec1](https://github.com/a1exxx779/saaS-future-project/commit/7f9cec17d5c25f4ad4707450234a8b84a3f0ccd8))


### Bug Fixes

* **agent:** call a killed app out of memory only when Kubernetes does, and report init containers that never finish ([385ea56](https://github.com/a1exxx779/saaS-future-project/commit/385ea56f4025d894960419d787959845edf1d783))
* **copilot:** send people to the incident for fixes the chat can't send ([5b7d4fa](https://github.com/a1exxx779/saaS-future-project/commit/5b7d4faf4a171998e6746686d09ce9060fdd667c))
* **diagnosis:** tell the AI that exit code 137 only means killed ([8a2c802](https://github.com/a1exxx779/saaS-future-project/commit/8a2c802f6e2d4276e1ce17205608757c6c9c52b1))
* **remediation:** call the next step what it is in the cluster's problems ([e7863fd](https://github.com/a1exxx779/saaS-future-project/commit/e7863fd2065fd550dfa686cc47a625d1d599d54d))
* **remediation:** say to remove the cause after a job was run again in vain ([19652a4](https://github.com/a1exxx779/saaS-future-project/commit/19652a41899d366b25c71f7d0ae452fdc2cf004b))
* **remediation:** say when a rolled-back version was released again ([32c8b5a](https://github.com/a1exxx779/saaS-future-project/commit/32c8b5a3c41e75a6dae2de427bd294931ca75f56))
* **ui:** open the part of the rules that has to change, every time ([9cabc7c](https://github.com/a1exxx779/saaS-future-project/commit/9cabc7c917bd3429b3898eea76535fa9b20a520e))

## [2.9.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v2.8.0...zelqora-v2.9.0) (2026-12-31)


### Features

* **alerts:** link each alert to its incident, and say why ([745ceb3](https://github.com/a1exxx779/saaS-future-project/commit/745ceb39288d14336eb19c0c75aae33ea15ef5f8))
* **clusters:** show what changed on one time line ([5385f60](https://github.com/a1exxx779/saaS-future-project/commit/5385f60c46291460c04a699e6abb298a7902ac03))
* **frontend:** connecting a cluster says what to check and to expect ([b9d9711](https://github.com/a1exxx779/saaS-future-project/commit/b9d97112b35cd446c6211efae2e5e88bec431376))
* **frontend:** incidents and long lists that fit a phone ([5980e6a](https://github.com/a1exxx779/saaS-future-project/commit/5980e6a9850b38bae710a91775e3d51b5ad18a6b))
* **frontend:** links, reload and Back keep your view ([df1a585](https://github.com/a1exxx779/saaS-future-project/commit/df1a58584f7081e2404cb9653495a72ae8a56efe))
* **frontend:** load pages with still shapes, without jumps ([5d322db](https://github.com/a1exxx779/saaS-future-project/commit/5d322dbbab099af58f635cc9b4fb121552c14eed))
* **frontend:** use lists and pages from the keyboard ([f6de9d6](https://github.com/a1exxx779/saaS-future-project/commit/f6de9d698b6d2981a01a75a54978bb2dc3d7f3e4))
* **scim:** take groups from the identity provider and give them roles ([52a4875](https://github.com/a1exxx779/saaS-future-project/commit/52a487551993d82f3a8fa22225ca1f7420d84c46))
* **ui:** a menu of nine entries, with tabs for the rest ([39fbb08](https://github.com/a1exxx779/saaS-future-project/commit/39fbb08da9bfefa9193fd39c6eb4ce8da482ac8e))
* **ui:** an incident list you can read at a glance ([a34426a](https://github.com/a1exxx779/saaS-future-project/commit/a34426a008491fa188a195004bff6ac225fbf242))
* **ui:** an open incident in four steps ([2665e4b](https://github.com/a1exxx779/saaS-future-project/commit/2665e4b3c9cdf374e1bea2d1f6c8cca8238bba4c))
* **ui:** an Overview that answers first ([1901b45](https://github.com/a1exxx779/saaS-future-project/commit/1901b4553cab8dbbd550a2b9413b59ed4ebe461e))
* **ui:** approvals only decide, automation has the rules ([b469329](https://github.com/a1exxx779/saaS-future-project/commit/b4693294f2409f580b0847b4e6b77db91084605b))
* **ui:** calmer cluster tables ([90bfaa3](https://github.com/a1exxx779/saaS-future-project/commit/90bfaa3429f3fc60c1ba64a1bd082831211821ca))
* **ui:** costs as their own tab, guides on Help, tools in the account menu ([bf0ec16](https://github.com/a1exxx779/saaS-future-project/commit/bf0ec1696a704db5cf49e97597f88c89d2938292))
* **ui:** say what every button does, on the page ([47901d4](https://github.com/a1exxx779/saaS-future-project/commit/47901d4369298452b7917c36d6db2bdcac84898a))
* **ui:** settings in short pages ([c520d94](https://github.com/a1exxx779/saaS-future-project/commit/c520d94c3513c8212b26ba1b4cbe32921f4b5ab2))


### Bug Fixes

* **auth:** stay signed in when a page is reloaded while it renews the session ([232938e](https://github.com/a1exxx779/saaS-future-project/commit/232938ee249ecfe50365c640aae8a12336fe9a00))
* **deploy:** let migrations past connections left open ([436acce](https://github.com/a1exxx779/saaS-future-project/commit/436acce9bc80e3a4335c328fa4df1207248c91f3))
* **ui:** keep a role chosen for a group just as the card appears ([50e1a48](https://github.com/a1exxx779/saaS-future-project/commit/50e1a481faed83a622244f41407e8d3ff6aca699))

## [2.8.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v2.7.0...zelqora-v2.8.0) (2026-12-30)


### Features

* **agent:** say the new memory limit before a fix is approved ([bb0bd52](https://github.com/a1exxx779/saaS-future-project/commit/bb0bd52b5a0d1447ec55b1f3d33ca0f11ddf8d11))
* **backup:** back up the database every night and rehearse the restore ([291930b](https://github.com/a1exxx779/saaS-future-project/commit/291930b768a7699936b93d2b5f2079f595be16e9))
* **gitops:** connect several Git repositories, each for its own clusters ([5e6cf84](https://github.com/a1exxx779/saaS-future-project/commit/5e6cf849724e81ee8873f65c66251681be8e53a3))
* **gitops:** send fixes to Helm charts as pull requests ([00ececc](https://github.com/a1exxx779/saaS-future-project/commit/00ececc0f05507209edf7cda27e77dfa13cd6266))
* **gitops:** send fixes to the repository as pull requests ([1308327](https://github.com/a1exxx779/saaS-future-project/commit/13083276adc3fc824cc8b96324adfdebbd3895ce))
* **gitops:** send rollbacks to the repository as pull requests ([548638e](https://github.com/a1exxx779/saaS-future-project/commit/548638e8b8b6073cec3676b82a67478ab4f51bbc))
* **server:** tell the operators when ZELQORA itself has a problem ([5b346ed](https://github.com/a1exxx779/saaS-future-project/commit/5b346edd2c85167678987c86241f43daed51302d))
* **server:** trace the background jobs, and time them in the load benchmark ([b7e0a43](https://github.com/a1exxx779/saaS-future-project/commit/b7e0a436073463e7b2f8f3d063650fb0f856c668))
* **ui:** one name for each thing, and no controls that do nothing ([ecdbebf](https://github.com/a1exxx779/saaS-future-project/commit/ecdbebf15afa49b62be0e0c7b6692c4b39bb75fb))


### Bug Fixes

* **frontend:** never look fine without data ([1ea8739](https://github.com/a1exxx779/saaS-future-project/commit/1ea8739d6242b4814b3169fa5ffa58e6a087bbc1))
* **gitops:** don't show a command for a fix that Git delivers ([286c887](https://github.com/a1exxx779/saaS-future-project/commit/286c8875837e52e75a4c06a6b6759e098b8bcc96))
* **gitops:** offer Git after an error came back, and accept page addresses ([b9491ea](https://github.com/a1exxx779/saaS-future-project/commit/b9491ea4315bc0c46dba72a8e7271ad4181220aa))
* **remediation:** name the old memory limit where the undo puts it back ([83b63f5](https://github.com/a1exxx779/saaS-future-project/commit/83b63f51bd570519e67423000f75c4e4ab12274f))
* **server:** keep database calls off the server's event loop ([3fae909](https://github.com/a1exxx779/saaS-future-project/commit/3fae909bbfab3be51344aacfe9723cb5ceb7140d))
* **ui:** show only the cluster buttons a role can use ([7db6f99](https://github.com/a1exxx779/saaS-future-project/commit/7db6f99443ca07705c094a6845adf88c90ddbf06))

## [2.7.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v2.6.0...zelqora-v2.7.0) (2026-12-29)


### Features

* **agent:** connect through a proxy, and start from ready-made runbooks ([2398a02](https://github.com/a1exxx779/saaS-future-project/commit/2398a028d8963a015b69bb4729a45af8fd0a0e3c))
* **auth:** keep the browser's refresh token in a cookie scripts can't read ([06af148](https://github.com/a1exxx779/saaS-future-project/commit/06af1484e2e83d0f2b82a30691a8786d406c9055))
* **gitops:** compare with any Git host, and follow Kustomize bases ([e831356](https://github.com/a1exxx779/saaS-future-project/commit/e831356bd82f7fbe2b14f63e835cb7215a06284f))
* **security:** replace the encryption key without losing what it protects ([90ec18a](https://github.com/a1exxx779/saaS-future-project/commit/90ec18aed4bf35ce0264469881a0a795686e2607))

## [2.6.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v2.5.0...zelqora-v2.6.0) (2026-12-29)


### Features

* **accounts:** invite somebody to start an organization of their own ([96f9545](https://github.com/a1exxx779/saaS-future-project/commit/96f9545c6430ec9aedc2c6d307b1f558df2a1d47))
* **agent:** report apps that never become ready and pods that can't start ([d220f9d](https://github.com/a1exxx779/saaS-future-project/commit/d220f9d63837d69985a6dc5723d5c93159e60a1d))
* **agent:** report failed jobs and volumes that are almost full ([13fea62](https://github.com/a1exxx779/saaS-future-project/commit/13fea62f7db4a98f3796d3ea973fbd768f4a728d))
* **frontend:** grouped menu and a one-row header ([197e3ac](https://github.com/a1exxx779/saaS-future-project/commit/197e3ac948fbb56ca1efdfa17d3c071469935404))
* **frontend:** new shared look, own fonts and no emoji ([15ad733](https://github.com/a1exxx779/saaS-future-project/commit/15ad73387a647bfc0c333eea5f516b90bd03fdd2))
* **remediation:** lower a request that no node can satisfy ([e01e4e9](https://github.com/a1exxx779/saaS-future-project/commit/e01e4e932ddd5f48846a737737cb1c34f6e9fb5e))
* **remediation:** run a failed job again and make a full volume bigger ([8251d88](https://github.com/a1exxx779/saaS-future-project/commit/8251d886cee4111d00e0d4dd3b5681d2d9ee3ab1))
* **ui:** go to any page or cluster with Ctrl+K ([1b58748](https://github.com/a1exxx779/saaS-future-project/commit/1b58748b338570c6ac684cacbdea7a098d4d1084))
* **ui:** one kind of table for clusters, nodes and failing pods ([e742f51](https://github.com/a1exxx779/saaS-future-project/commit/e742f51594a2d1021ef3e5452e7707985b254477))
* **ui:** one version of each view, in plain words ([b24b721](https://github.com/a1exxx779/saaS-future-project/commit/b24b721ba99c7f13d229f91d856a6700874348ae))
* **ui:** Organization, Settings and FAQ in the new look ([1fe08f1](https://github.com/a1exxx779/saaS-future-project/commit/1fe08f123d624be64003eb8b17192dc3b5912860))
* **ui:** put Namespaces and Resources on the fleet's table ([228c2bc](https://github.com/a1exxx779/saaS-future-project/commit/228c2bc6b98a8c50ccb1c50c03770076ea3d6317))
* **ui:** Reports, costs and GitOps drift in the new look, estimates marked ([7298370](https://github.com/a1exxx779/saaS-future-project/commit/72983707736ff11a0ee319ad48f023463749e47f))
* **ui:** restyle the last dialogs, and finish the redesign's final check ([c05f414](https://github.com/a1exxx779/saaS-future-project/commit/c05f41409c2b3ca91da338ac2b0ec9e24068c2b2))
* **ui:** Runbooks, Alerts and Audit Log in the new look ([fc28408](https://github.com/a1exxx779/saaS-future-project/commit/fc28408d03b3fcda8ee6be62ae9fd72790483029))
* **ui:** say what waits, what it did and what is allowed on Approvals ([a2141b2](https://github.com/a1exxx779/saaS-future-project/commit/a2141b211dedaa1c11991f0a67c5f2d87bc2e0d8))
* **ui:** show a new organization its first steps, and tour the real screen ([2845b7e](https://github.com/a1exxx779/saaS-future-project/commit/2845b7ebf80635f0e2dab1bf6d35f0eb880163a5))
* **ui:** show the clusters as a place in 3D, with the same as a list ([c8f08ab](https://github.com/a1exxx779/saaS-future-project/commit/c8f08ab92a4b2cdf7c481eab9ed9e2b99f7faa33))
* **ui:** sign in through doors that open onto the app ([57cd749](https://github.com/a1exxx779/saaS-future-project/commit/57cd7491caf957cbac6b69bd1bb7e9a2ba620479))
* **ui:** start the Overview with what needs attention ([14d4e1e](https://github.com/a1exxx779/saaS-future-project/commit/14d4e1e9d95e237a36a7712a53fbd571f9c83545))
* **ui:** tell an incident as one story, with the copilot next to it ([6a07467](https://github.com/a1exxx779/saaS-future-project/commit/6a07467209033d5f5e9c1057bb319f1af21398d0))


### Bug Fixes

* **agent:** don't report a job's single failed attempt as a failing pod ([91dbe56](https://github.com/a1exxx779/saaS-future-project/commit/91dbe56151674820cb331fd209ba75200c5ef888))
* **agent:** don't report a pod that is being deleted as failing ([eafb1f6](https://github.com/a1exxx779/saaS-future-project/commit/eafb1f6091c6c8874c06cfcf98d82bb4cfe0f49f))
* **agent:** don't report the pods of a job that was just deleted ([a0c0023](https://github.com/a1exxx779/saaS-future-project/commit/a0c002384ae9c6494b7e7a101056da3ae0f33abd))
* **agent:** say why a report was refused, and check the token on install ([0e3b32d](https://github.com/a1exxx779/saaS-future-project/commit/0e3b32da4e010295dec6526b898e99477171ea50))
* **deploy:** let Render deploy every merge that passed CI ([c5fea37](https://github.com/a1exxx779/saaS-future-project/commit/c5fea37c7d4c6aaffc8d499455acd1c69fb55fb4))
* **events:** don't call a job or volume a pod once a fix is proposed ([0fa2b18](https://github.com/a1exxx779/saaS-future-project/commit/0fa2b18298ca1886ade70210251060129baccdda))
* **incidents:** keep a crashing pod's incident open until it is really steady ([455572f](https://github.com/a1exxx779/saaS-future-project/commit/455572f0e170ebaa8aa6e991f6d76fa25a3bea47))
* **incidents:** keep the full explanation in the stored diagnosis ([45bcde2](https://github.com/a1exxx779/saaS-future-project/commit/45bcde2730fad57e36eaf2ea97c48eb955ab0c0d))
* name no container that wasn't reported, and say when a fix is still being measured ([a271b49](https://github.com/a1exxx779/saaS-future-project/commit/a271b495e1a27aed6acc22497c862ccbe9563bea))
* **remediation:** don't propose a rejected fix again with the next report ([071303d](https://github.com/a1exxx779/saaS-future-project/commit/071303dc02bf7e8423760bd4fb61a0cca1d906ea))
* **remediation:** leave suspended CronJobs alone, propose a failed fix once ([a5de51a](https://github.com/a1exxx779/saaS-future-project/commit/a5de51abcc87bb72528fadf900c16d0735e7f4f0))
* **remediation:** roll a crashing new version back to the last one that worked ([66e830b](https://github.com/a1exxx779/saaS-future-project/commit/66e830b94e7179bd756f1907baf6c77b64b17ed8))
* **reports:** keep incidents and fixes for the 30 days reports cover ([69576df](https://github.com/a1exxx779/saaS-future-project/commit/69576dfb14b588fd602583f615744b1e1c7d780c))
* **ui:** never call a pod recovered when its cluster sends no data ([93cb767](https://github.com/a1exxx779/saaS-future-project/commit/93cb767e2e0305af979b760d88dc449d727447bf))

## [2.5.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v2.4.0...zelqora-v2.5.0) (2026-12-25)


### Features

* **auth:** let the operator limit sign-up to invited people ([29397d9](https://github.com/a1exxx779/saaS-future-project/commit/29397d94327d455521317808dc2c1b6683cde200))
* **org:** download all data of an organization, and delete it ([c51dc2d](https://github.com/a1exxx779/saaS-future-project/commit/c51dc2d2b940677dd53c6d2e56d3c1ab4138952f))


### Bug Fixes

* **deploy:** say in the log when the first admin can't be created ([be8f028](https://github.com/a1exxx779/saaS-future-project/commit/be8f028564067fa25041bfd87d81d362dc4c20f2))
* **gitops:** change, remove and check the connected repository ([0fa903e](https://github.com/a1exxx779/saaS-future-project/commit/0fa903e06b549c5752b05393dd051a41094fd641))
* **gitops:** ignore answers that arrive after a newer request ([601a8a5](https://github.com/a1exxx779/saaS-future-project/commit/601a8a54d5e62dc0e5455c2e8b15d7d3fa61f3f3))
* **org:** accept the organization's name as phones type it ([f199601](https://github.com/a1exxx779/saaS-future-project/commit/f199601ceb202da64cdb47b7a5b4df2576225898))
* small corrections across settings, sign-in, the API and the header ([993525d](https://github.com/a1exxx779/saaS-future-project/commit/993525df19444c7b48b3eb830b2b97784447224c))

## [2.4.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v2.3.0...zelqora-v2.4.0) (2026-12-24)


### Features

* **agent:** report the cloud provider, mask messages and events, match fixes by owner ([e54e61f](https://github.com/a1exxx779/saaS-future-project/commit/e54e61f8b79ca5ebd9558670b1ae3bea19dadf6b))
* **clusters:** list clusters as summaries and load pods when one is opened ([0b08525](https://github.com/a1exxx779/saaS-future-project/commit/0b08525fa06fc68c79c524db830f5c26c90efe7d))
* **deploy:** run ZELQORA as one service on Render's free plan ([e518e4f](https://github.com/a1exxx779/saaS-future-project/commit/e518e4f8d708edb8be6a2fe75b81908564e463c3))
* **incidents:** one page for current and past incidents ([b3cd643](https://github.com/a1exxx779/saaS-future-project/commit/b3cd643ab805841abba3901cebfe111b0970e174))
* **ui:** fit seven pages to a phone screen ([e1e851e](https://github.com/a1exxx779/saaS-future-project/commit/e1e851e8b868600cb61a06bcb9f6802134fd6604))


### Bug Fixes

* mask more secrets in logs, and make four views tell the truth ([0d39779](https://github.com/a1exxx779/saaS-future-project/commit/0d39779f45563280e377a8a8a6fb91740f17caca))
* show only what was read from Git, and mask secrets on arrival ([4d5b7fb](https://github.com/a1exxx779/saaS-future-project/commit/4d5b7fb9a7639165e124392e5acdc80cbfa7b913))
* **ui:** keep the chosen namespace and its details on screen ([406c42a](https://github.com/a1exxx779/saaS-future-project/commit/406c42a0a49b7931842eadf154630d15f919d650))

## [2.3.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v2.2.0...zelqora-v2.3.0) (2026-12-24)


### Features

* **ai:** let the AI look evidence up before it diagnoses (v4 item 21, part A) ([2b04f28](https://github.com/a1exxx779/saaS-future-project/commit/2b04f28aa8316a6bcfad1e1d44b9524c4405a9f1))
* **audit:** export the audit log to Splunk or a signed webhook (v4 item 22, part A) ([48d7d9c](https://github.com/a1exxx779/saaS-future-project/commit/48d7d9c680d82c371fc133f6b347e6314b9ed406))
* **auth:** change your password on the Settings page ([43921d9](https://github.com/a1exxx779/saaS-future-project/commit/43921d9241fdcefe1eca85a7473a23bdb1cbbaf6))
* **auth:** confirm email addresses at sign-up and email invites ([8cc47f7](https://github.com/a1exxx779/saaS-future-project/commit/8cc47f7fd7f1f0b84c370934d512624fc1125a1d))
* **auth:** let identity providers manage users over SCIM (v4 item 22, part D) ([843bbc3](https://github.com/a1exxx779/saaS-future-project/commit/843bbc3e355966bd8143ef707b5f4db846678594))
* **auth:** let people reset a forgotten password by email ([050dabe](https://github.com/a1exxx779/saaS-future-project/commit/050dabea6194a9dced9e5020f264a7514bdaad82))
* **auth:** sign in with SAML 2.0 (v4 item 22, part C) ([469b83f](https://github.com/a1exxx779/saaS-future-project/commit/469b83fd69a4766b5089ca914b8414d57238aaf6))
* **plans:** limit clusters and users by plan (v4 item 22, part B) ([3f69e7c](https://github.com/a1exxx779/saaS-future-project/commit/3f69e7cf45ccf36552dd529961fb8c4207b2c862))
* **plans:** limit nodes as well as clusters and users ([0cc1b45](https://github.com/a1exxx779/saaS-future-project/commit/0cc1b45afef9b5f07d5460df0a222af3bc503edf))


### Bug Fixes

* **ai:** give the investigation the lines around a match and a node's state ([8ca77b7](https://github.com/a1exxx779/saaS-future-project/commit/8ca77b7991e2c8afd3c5432b4040a38d91ce2656))
* **ai:** let OpenAI-style models answer the investigation through a tool ([e7b3c74](https://github.com/a1exxx779/saaS-future-project/commit/e7b3c74453241ae95b6283881908cbcba749e56d))
* **ai:** send Loki and Prometheus data to the model once ([ea6f9fa](https://github.com/a1exxx779/saaS-future-project/commit/ea6f9faca253ffa8266bfc23055fe9c54a533d81))
* **ai:** stop counting a pod's memory and CPU twice ([aa653dd](https://github.com/a1exxx779/saaS-future-project/commit/aa653dd9654ae990065b6c97f8695bd34fd094d3))
* **auth:** close what a departing user could keep after SCIM takes access away ([238d711](https://github.com/a1exxx779/saaS-future-project/commit/238d711e58b04ec07dbe9e3bb84895cd9657f61c))
* **auth:** refuse the SAML login code as an access token ([256bd71](https://github.com/a1exxx779/saaS-future-project/commit/256bd71bc361f90c517b097d759331829fe8295e))
* **telemetry:** deliver live updates and show proposed runbooks ([e98f1d1](https://github.com/a1exxx779/saaS-future-project/commit/e98f1d1b465872f7dbe07bb100014b470aa35808))
* **ui:** keep the audit log's filter bar on a phone's screen ([5632e25](https://github.com/a1exxx779/saaS-future-project/commit/5632e253274277c8104fb8a694f3c376d837e92c))

## [2.2.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v2.1.0...zelqora-v2.2.0) (2026-12-15)


### Features

* **ai:** let organizations use Claude and Azure OpenAI with their own key (v4 item 29, part A) ([64c537f](https://github.com/a1exxx779/saaS-future-project/commit/64c537f24713c8d580251f46f257065e35b7312e))
* **ai:** validate the AI diagnosis against a schema and score it on known incidents (v4 item 14) ([456e3c0](https://github.com/a1exxx779/saaS-future-project/commit/456e3c017b9e13863cc2057ffcd1c901912dcb4f))
* **frontend:** accessibility pass, checked by axe in Playwright (v4 item 16, part B) ([22a443e](https://github.com/a1exxx779/saaS-future-project/commit/22a443e13bc05f313238c118b2b06a44671d21e1))
* **observability:** trace the API's requests and database queries with OpenTelemetry (v4 item 15) ([32b9bc6](https://github.com/a1exxx779/saaS-future-project/commit/32b9bc62b0e61a1bc22060e2b78020a49e7e49fe))
* **remediation:** dry run and preview for fixes waiting for approval (v4 item 19, part A) ([2d85edb](https://github.com/a1exxx779/saaS-future-project/commit/2d85edb011f5a6b2f946150e4a643995c2d3d7da))
* **remediation:** rollback plan for fixes waiting for approval (v4 item 19, part B) ([a124aa6](https://github.com/a1exxx779/saaS-future-project/commit/a124aa6476f652d810c4f982b27cc3ba3c4cc45d))
* **remediation:** Runbooks page and runbooks proposed for linked error types (v4 item 20, part B) ([58eec08](https://github.com/a1exxx779/saaS-future-project/commit/58eec080aafdd72b85f71e1df762a7a590b609ab))
* **remediation:** runbooks, customer-defined fixes under the same signing and policy (v4 item 20, part A) ([d0f5ecf](https://github.com/a1exxx779/saaS-future-project/commit/d0f5ecf2d5fabed208cfd5b75280cff3f44c1d5a))
* **settings:** offer Claude and the other AI providers in Bring Your Own AI (v4 item 29, part B) ([d740267](https://github.com/a1exxx779/saaS-future-project/commit/d740267e8b35487ddac4c5012ec1ab8e1217ca28))


### Bug Fixes

* agent memory with Trivy Operator, OpenAI reasoning models, a security score that tells clusters apart (v4 item 30) ([dd800a9](https://github.com/a1exxx779/saaS-future-project/commit/dd800a9f522fa3ca503d0788a28b5d92eb79a730))
* **agent:** dry-run a restart as the patch kubectl rollout restart makes ([99197ef](https://github.com/a1exxx779/saaS-future-project/commit/99197ef43f6bd243e1ad52d0623e855148fc7501))
* **agent:** QA round 5, a failed pod listing no longer closes every incident ([a73c4c7](https://github.com/a1exxx779/saaS-future-project/commit/a73c4c71a233d7f71cbdd740cade153b9eb0d36b))
* **ai:** stop the evaluation with a clear error when the provider refuses the key ([4d08534](https://github.com/a1exxx779/saaS-future-project/commit/4d08534b7166b92d9115fdd7ec35bab482a90a9b))
* **ai:** wait before retrying an evaluation call that hit a rate limit ([c0561df](https://github.com/a1exxx779/saaS-future-project/commit/c0561dfd6cbbc7162468c8bc59bb9ef4813e0c9e))
* **api:** QA round 1, a route-wide test harness and three fixes it found ([2dd4d34](https://github.com/a1exxx779/saaS-future-project/commit/2dd4d34773ba719b5cdb70711f0648b6d2f1b527))
* **frontend:** make dropdown options readable on Windows ([1568d17](https://github.com/a1exxx779/saaS-future-project/commit/1568d17cbe7cfe2c9349390c37b282e71122c6db))
* **observability:** install greenlet and keep request tracing when database tracing can't load ([0afe4e4](https://github.com/a1exxx779/saaS-future-project/commit/0afe4e45eeadb49a3fa01bc2c55ae25c21a209f7))
* QA round 3, locked read-then-insert paths and fast Redis fallbacks ([a038d37](https://github.com/a1exxx779/saaS-future-project/commit/a038d3786622c3866eef85ef752e9501131079d9))
* QA round 4, the frontend under failure, slow APIs and several tabs ([12e2192](https://github.com/a1exxx779/saaS-future-project/commit/12e2192a424d0e9b4080c85b59827865258a2da3))
* QA round 6, live events recover after a dead Redis connection; fix traffic in the load benchmark ([647c0bc](https://github.com/a1exxx779/saaS-future-project/commit/647c0bca6375fc29c42928d9f3d17acb3c145aa2))
* **remediation:** QA round 2, conditional fix status changes and a per-cluster queue lock ([c07ac06](https://github.com/a1exxx779/saaS-future-project/commit/c07ac06ca15d8c306f0f524ef8691406c8020011))

## [2.1.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v2.0.0...zelqora-v2.1.0) (2026-12-13)


### Features

* **agent:** read Trivy Operator's vulnerability, config audit and compliance reports (v4 item 13, part B) ([60b6d12](https://github.com/a1exxx779/saaS-future-project/commit/60b6d1228725861f25d3bb12944f1663531e83ff))


### Bug Fixes

* **agent:** catch containers that may run as root and label checks with their real standard (v4 item 13, part A) ([b140c15](https://github.com/a1exxx779/saaS-future-project/commit/b140c1512d877b586c5692be8ee5cb591f132e97))
* **compose:** mark Postgres healthy only once it accepts TCP connections ([769901f](https://github.com/a1exxx779/saaS-future-project/commit/769901f290f8b18380f209abfdd533fe820263bf))

## [2.0.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.14.1...zelqora-v2.0.0) (2026-12-13)


### ⚠ BREAKING CHANGES

* **remediation:** agents before 1.6.0 run no fixes, and an agent without the server's public key runs none. Deployments must set ACTION_SIGNING_PRIVATE_KEY.

### Features

* **agent:** publish the agent chart as signed OCI chart zelqora-agent (v4 item 8, part A) ([14135e1](https://github.com/a1exxx779/saaS-future-project/commit/14135e1264399e826c36e764d2f10dca418b03f0))
* **agent:** read-only onboarding, namespace-scoped remediation, token off the command line (v4 item 8, part B) ([fdbec78](https://github.com/a1exxx779/saaS-future-project/commit/fdbec7855da75ffd8429412ee697791f76fa3780))
* **alerts:** alert destinations per organization (v4 item 5, part A) ([e4741bf](https://github.com/a1exxx779/saaS-future-project/commit/e4741bfe3e4131229c7f232eeac3e70494e620bb))
* **alerts:** alert destinations settings UI; retire the browser Slack URL (v4 item 5, part B) ([88f968e](https://github.com/a1exxx779/saaS-future-project/commit/88f968edd8ce7249e1a87358a4ad0f614c6b05ad))
* **api:** paginate GET /clusters and follow the pages in the UI (v4 item 10, part B) ([1fa9147](https://github.com/a1exxx779/saaS-future-project/commit/1fa91475e16a408b2fad38403348109044fe31f2))
* **audit:** check the audit chain from a signed checkpoint; append without loading the log (v4 item 17, part B) ([ebbff94](https://github.com/a1exxx779/saaS-future-project/commit/ebbff94c46facf9f47f6bb77e9c8b6c65e43a4bd))
* **backend:** collect kubeconfig clusters in the worker, not in requests (v4 item 10, part A) ([5a0522e](https://github.com/a1exxx779/saaS-future-project/commit/5a0522eac5f7c86b13237f9904ae30ee6ce1d2e8))
* **backend:** run the API and the background worker as separate processes (v4 item 9, part A) ([96972d9](https://github.com/a1exxx779/saaS-future-project/commit/96972d9b7f1a084a97bd554eb752c3c87138d931))
* **backend:** share the response cache and login lockout across API processes (v4 item 9, part B) ([9040de5](https://github.com/a1exxx779/saaS-future-project/commit/9040de5c2b9702b55685eebd955afc1559368c0e))
* **bench:** run the load benchmark on PostgreSQL in CI (v4 item 12, part 1) ([e3a020c](https://github.com/a1exxx779/saaS-future-project/commit/e3a020c382d459c29d88fbe9a8642e8585422730))
* **clusters:** agent-only connection for real clusters on the hosted service (v4 item 27) ([2ac616c](https://github.com/a1exxx779/saaS-future-project/commit/2ac616c051014730f1aa2c2da7ea01c99ffafe3a))
* **clusters:** tell users when a cluster's agent is out of date (v4 item 24, part B) ([c5cc41e](https://github.com/a1exxx779/saaS-future-project/commit/c5cc41e0a273795537b7b3303fbfd2fa3f9d0157))
* **frontend:** on-call pages fit phones and tablets (v4 item 11, part B) ([044f65e](https://github.com/a1exxx779/saaS-future-project/commit/044f65e26b15f75df24a22b17367b3e48fc63745))
* **frontend:** responsive app shell for phones and tablets (v4 item 11, part A) ([a296acf](https://github.com/a1exxx779/saaS-future-project/commit/a296acf74d3a649dfa3cb040e11823d766b05e41))
* **remediation:** Ed25519-signed fixes, with the HMAC kept for older agents ([#48](https://github.com/a1exxx779/saaS-future-project/issues/48) carry-over, part A) ([ff32edd](https://github.com/a1exxx779/saaS-future-project/commit/ff32edd9a9bd0a89b23470300785b7866da63fb6))
* **remediation:** fixes run only with the server's Ed25519 signature ([#48](https://github.com/a1exxx779/saaS-future-project/issues/48) carry-over, part B) ([1c0cc1c](https://github.com/a1exxx779/saaS-future-project/commit/1c0cc1cd703b72e8fdf9d03ed54cecceda904ea4))
* **remediation:** show whether a restart will interrupt users instead of promising zero downtime ([407aa7e](https://github.com/a1exxx779/saaS-future-project/commit/407aa7e4795f9d895e733279ef2414a1912bfa4f)), closes [#75](https://github.com/a1exxx779/saaS-future-project/issues/75)
* **telemetry:** daily-partitioned snapshot history and a real 24h chart (v4 item 17, part A) ([7144e57](https://github.com/a1exxx779/saaS-future-project/commit/7144e5794f2e32a01af3456351c07c95aa00a9d7))
* **tenancy:** no fallback to the default organization (v4 item 4, part B) ([cf5ebdc](https://github.com/a1exxx779/saaS-future-project/commit/cf5ebdc379dc13c1759ee3a77e1052f94da9815d))
* **tenancy:** organizations table and hard tenant isolation (v4 item 4, part A) ([0aade59](https://github.com/a1exxx779/saaS-future-project/commit/0aade5996833b97c6ede6eb7b12b1e4a2ce82290))


### Bug Fixes

* **agent:** a crash-looping pod between restarts is not reported as fixed ([f42c221](https://github.com/a1exxx779/saaS-future-project/commit/f42c221790acc840fa3fbea804c6f691321c9e88))
* **agent:** self-heal fixes the pod's real owner and only reports success when the error is gone (v4 item 23, part B) ([1433a69](https://github.com/a1exxx779/saaS-future-project/commit/1433a69c631cf550bb785a0403f2088769612e88))
* **audit,telemetry:** findings from the item 17 review (v4 item 17, part B) ([78dc0ec](https://github.com/a1exxx779/saaS-future-project/commit/78dc0ecff327dc95d81b8f65496df669d9468797))
* **backend:** classify a failed connection probe by its error, not its text ([db3fee3](https://github.com/a1exxx779/saaS-future-project/commit/db3fee326af8f16e0cd2c6ab0fb484a9e2b07f06))
* **chart:** keep one ClusterRole name across RBAC profiles ([091acdd](https://github.com/a1exxx779/saaS-future-project/commit/091acdd230fb4613a307eb8174164d1e0c7fd861))
* **clusters:** never replace newer cluster state; quote install commands (v4 item 26, part F) ([fb1a685](https://github.com/a1exxx779/saaS-future-project/commit/fb1a685615fb0618c69fe04b7dff00409909bae6))
* **clusters:** working switch to the agent and safer revisions (v4 item 28) ([8f55cf9](https://github.com/a1exxx779/saaS-future-project/commit/8f55cf9bd5bf35c7792b01d965de310bec9a8631))
* **e2e:** update Playwright specs for item 3 and drop remaining SLA wording ([0165210](https://github.com/a1exxx779/saaS-future-project/commit/0165210071dfcad70bdf64f27260225605804c69)), closes [#75](https://github.com/a1exxx779/saaS-future-project/issues/75)
* **incidents:** match incidents per namespace and keep analysis fresh (v4 item 26, part D) ([9c3072c](https://github.com/a1exxx779/saaS-future-project/commit/9c3072c9dcef782d31032c8c02ced89d566b0836))
* **k8s:** fail fast on unreachable API servers instead of retrying 3 times ([a8d45cc](https://github.com/a1exxx779/saaS-future-project/commit/a8d45cc4778a06e2b6ab2df3e2b2eb38cb3b80b5))
* **remediation:** accurate regressions, live updates, resent agent results (v4 item 25) ([8ccb05d](https://github.com/a1exxx779/saaS-future-project/commit/8ccb05d153f48aa0028772bfd374b3e5c00e9a86))
* **remediation:** an OnDelete pod replacement isn't the old delete-pod fallback ([07a388a](https://github.com/a1exxx779/saaS-future-project/commit/07a388aa41802fc14e3ecf855d5241fb09a90bd3))
* **remediation:** catch fixes that don't hold, cap memory raises, handle OnDelete workloads (v4 item 24, part A) ([027ad7d](https://github.com/a1exxx779/saaS-future-project/commit/027ad7df9d27789ba7cdb8ec540e48dbfa0e9baa))
* **remediation:** no fixes queued for kubeconfig clusters (v4 item 26, part C) ([a3d9b12](https://github.com/a1exxx779/saaS-future-project/commit/a3d9b12a7865cb6140227286c9e20344015f76e7))
* **remediation:** review fixes for self-heal part B ([64efe33](https://github.com/a1exxx779/saaS-future-project/commit/64efe334585532608903a170b795fc5e7be47b54))
* **remediation:** self-heal applies the fix that matches the error and reports the real outcome (v4 item 23, part A) ([d9cb424](https://github.com/a1exxx779/saaS-future-project/commit/d9cb424a6af58a4241c3bedf412581b3263e6f4d))
* **remediation:** validate LLM actions and ship safe policy defaults (v4 item 1) ([41ae36a](https://github.com/a1exxx779/saaS-future-project/commit/41ae36afc4b49604d88984a4d766a36d43c51d38)), closes [#75](https://github.com/a1exxx779/saaS-future-project/issues/75)
* **remediation:** waiting fixes expire instead of running stale (v4 item 26, part B) ([b6a2899](https://github.com/a1exxx779/saaS-future-project/commit/b6a2899eb264d42de3d5795c113a793c74192ca1))
* **reports:** review fixes for item 3 (scorecard window, unknown and offline clusters) ([b1a0789](https://github.com/a1exxx779/saaS-future-project/commit/b1a07897869f16980be5b892439df1885a275db3)), closes [#75](https://github.com/a1exxx779/saaS-future-project/issues/75)
* **reports:** show only measured figures in reports and UI (v4 item 3) ([b13de88](https://github.com/a1exxx779/saaS-future-project/commit/b13de885097c541a70d5b08a1321362f9e69a15f)), closes [#75](https://github.com/a1exxx779/saaS-future-project/issues/75)
* **security:** ENVIRONMENT=test no longer relaxes production protections ([fad0692](https://github.com/a1exxx779/saaS-future-project/commit/fad06922d444a5e0f0520de6a30a57bfa2b99eb7)), closes [#75](https://github.com/a1exxx779/saaS-future-project/issues/75)
* **security:** read the client's address safely and limit agent pushes per token (v4 item 26, part A) ([b3ce88a](https://github.com/a1exxx779/saaS-future-project/commit/b3ce88abd20c071caac90f2999b23a1327f588b4))
* **security:** remove test-environment bypasses from app code (v4 item 2) ([deb6e60](https://github.com/a1exxx779/saaS-future-project/commit/deb6e60549f220fb277c1159548acfe5d5cdc45a)), closes [#75](https://github.com/a1exxx779/saaS-future-project/issues/75)
* **tenancy:** keep unknown-account sign-in audits; live events need an org (v4 item 4, part B) ([089448f](https://github.com/a1exxx779/saaS-future-project/commit/089448f801994129fc2ae3e6415f33b17b49d590))
* **usage:** report measured usage or none, never an estimate (v4 item 26, part E) ([abeac98](https://github.com/a1exxx779/saaS-future-project/commit/abeac98d8938aa879c3a4316ca131c8cc58acc57))

## [1.14.1](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.14.0...zelqora-v1.14.1) (2026-12-08)


### Bug Fixes

* **auth:** show the one-click demo admin sign-in only in development ([c7d1c71](https://github.com/a1exxx779/saaS-future-project/commit/c7d1c71d8b235a74626f9983e367b662a19e6f5d))

## [1.14.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.13.0...zelqora-v1.14.0) (2026-12-08)


### Features

* **p1:** distributed leader lock, threadpool DB offload, structured logging, request IDs, and self-metrics ([dfbd118](https://github.com/a1exxx779/saaS-future-project/commit/dfbd118894ba1e529db80313d9593d8d98d9e0aa))
* **p1:** migrate timestamp columns to DateTime(timezone=True) and standardize UTC handling ([fca7001](https://github.com/a1exxx779/saaS-future-project/commit/fca70018b7a134723986d5e7af6f9db49300872b))
* **p1:** provider-native Slack, PagerDuty, and Opsgenie webhook signatures and per-integration tokens ([71ac257](https://github.com/a1exxx779/saaS-future-project/commit/71ac2574285240d745090a3150612f08336e496c))
* **p1:** replace fetch monkey-patch with typed API client, adopt React Router, add Modal primitive and frontend CI ([0a90b7a](https://github.com/a1exxx779/saaS-future-project/commit/0a90b7adb27801fdaf5665fdeab51ea3f0522be9))
* **p1:** short-lived stream tokens, refresh/revocation, Helm cleanup, and release config ([6050725](https://github.com/a1exxx779/saaS-future-project/commit/6050725663fa2dd0cbd654a1ba412654ce70323f))
* **p2-2:** add tenant-scoped Prometheus & Loki observability context integration for AI diagnosis ([7063ca5](https://github.com/a1exxx779/saaS-future-project/commit/7063ca5c86ef64c3093647bce9ce10d380dd6731))
* **p2-3:** add tamper-evident SHA-256 audit hash chain, tenant backup/restore & load benchmark ([efcb5c6](https://github.com/a1exxx779/saaS-future-project/commit/efcb5c69471df04e6108c6023ec071fe567c32b6))
* **p2-4:** add tenant-scoped OIDC SSO (PKCE + JWKS) and Org Admin Console ([70a0cf7](https://github.com/a1exxx779/saaS-future-project/commit/70a0cf759be2e92041404175447f57e92c2d903e))
* **p2-5:** add Argo CD & Flux v2 live API status and Kustomize/Helm rendered GitOps drift ([447be56](https://github.com/a1exxx779/saaS-future-project/commit/447be56c18d0af46068ce62e09184b67fda405da))
* **p2-6:** add ConfigMap SHA-256 hash, Deployment revision & PodSpec template change tracking ([6d46369](https://github.com/a1exxx779/saaS-future-project/commit/6d46369d516516186d2f554bc47f3136f7b0d7bb))
* **p2-7:** add live AWS SigV4, Azure Retail, GCP Cloud Billing & OpenCost pricing APIs for Cost Radar ([2c14ed7](https://github.com/a1exxx779/saaS-future-project/commit/2c14ed70f7c182ce4e2dbd0df4e83dd4a1b64b39))
* **p2-fe2:** add Modal focus trap, migrate remaining 12 modals, respect prefers-reduced-motion, and default audioFx off ([df89dbe](https://github.com/a1exxx779/saaS-future-project/commit/df89dbea05de93573c6d1d7a7603ddafd86ead19))
* **p2-fe3:** add CSS design tokens, decompose ClusterDetailModal, add /showcase route, and TypeScript foundation ([5c9c89f](https://github.com/a1exxx779/saaS-future-project/commit/5c9c89ff73d96dc737b6e6566015ed13f350145e))


### Bug Fixes

* **auth:** cache revocation Redis client, prune expired DB JTIs, refresh SSE stream tokens, and handle expired-session logout ([b9bc7c0](https://github.com/a1exxx779/saaS-future-project/commit/b9bc7c026a46d8d3ebcb4661bb5641d6e479c245))
* **deploy:** attach SLSA provenance with cosign (GitHub attestations unavailable on private user repos) ([616a15a](https://github.com/a1exxx779/saaS-future-project/commit/616a15ab6a89842f69d87ded243a3c5e4442aab5))
* **e2e:** null-safe stored telemetry lists and scoped Add Cluster modal locators ([93f6ff0](https://github.com/a1exxx779/saaS-future-project/commit/93f6ff05f7ea3506a7b5403cd9f8019111250742))
* **frontend:** call startTerminalSocket and pass fallbackUrl in TerminalModal ([f37b1d3](https://github.com/a1exxx779/saaS-future-project/commit/f37b1d37b413412143872a89b40dbf7db4038383))
* **frontend:** re-apply startTerminalSocket and fallbackUrl in TerminalModal ([d8dd9dc](https://github.com/a1exxx779/saaS-future-project/commit/d8dd9dc9b4e25c3c4a39c836d686699aa1653992))
* **integrations:** support integration_id query param and return 422 on webhook validation errors ([6dbd26b](https://github.com/a1exxx779/saaS-future-project/commit/6dbd26b9b6013d2f2579c9a21088f8fbe9e4e8ef))
* **p0:** handle nullable scorecard/report fields cleanly and enforce raw push body limit ([424cf9b](https://github.com/a1exxx779/saaS-future-project/commit/424cf9bb3e5b4853509eb2a8f7e71f67c81a4641))
* **p0:** remove fabricated metrics, fake AI-chat success, and add push limits ([bbe958c](https://github.com/a1exxx779/saaS-future-project/commit/bbe958cf259a2e32954e6622980fb487a1adecf0))
* **p1:** atomic DB lease CAS takeover and bounded 404 metric labels ([879256e](https://github.com/a1exxx779/saaS-future-project/commit/879256e21f11a88b61ce2322ad6eb2cbf4338e94))
* **p1:** avoid logging git ls-remote command args containing auth_token ([ad19156](https://github.com/a1exxx779/saaS-future-project/commit/ad19156385b91d541fe9023d12fc555249ff76a9))
* **p1:** prevent Modal focus stealing on re-render and preserve ?cluster= deep-links on initial load ([8854232](https://github.com/a1exxx779/saaS-future-project/commit/88542325149a756801b7c0f41d2ce35db70d5d59))
* **p2-1:** scope zero-issue ai-scan provider fallback to user.org_id and re-export _sync_gitops_config_from_db ([1151dc2](https://github.com/a1exxx779/saaS-future-project/commit/1151dc2c9752e0cfd8e4cf5ecf18b8efa5f8f2b0))
* **p2-2:** skip Prometheus/Loki queries on diagnosis cache hit and guard runtime DNS errors inside try blocks ([0551b20](https://github.com/a1exxx779/saaS-future-project/commit/0551b2058091b0d27b4e3816b70b29088458ed2e))
* **p2-4:** encrypt PKCE code_verifier in state, verify OIDC discovery issuer & harden member deletion ([6739472](https://github.com/a1exxx779/saaS-future-project/commit/67394729f2f5c225a30b9bdc9d955b7934e15386))
* **p2-5:** validate flux_namespace RFC-1123, block saved token reuse on /verify & harden replica parsing ([28f6c29](https://github.com/a1exxx779/saaS-future-project/commit/28f6c297957f5bebaec83454ab163e3077bef481))
* **p2-6:** evict stale diagnosis cache before lookup, scope change correlation by namespace & prioritize referenced ConfigMaps ([133ac0a](https://github.com/a1exxx779/saaS-future-project/commit/133ac0a2e502ec08bf930b15128f7e0de29c7d92))
* **p2-6:** preserve ConfigMap/revision metadata on ClusterOverview, bound CHANGE_TRACKED retention & fix ConfigMap drift cmd ([d4086e0](https://github.com/a1exxx779/saaS-future-project/commit/d4086e05c19a0154d4fed4f64f57a9be82d5eb53))
* **p2-7:** preserve omitted fields on partial pricing PUT, parallelize provider fetches & paginate GCP SKUs ([43c98ae](https://github.com/a1exxx779/saaS-future-project/commit/43c98ae6f828db69195f78bcb076fd1e3c87983f))
* **p2-fe1:** harden cluster detail state reset, add root lockfile & CI registry guard, and surface CostRadarModal ([a9f7a33](https://github.com/a1exxx779/saaS-future-project/commit/a9f7a332c1fafea184ba841f7050e955934d5260))
* **p2-fe2:** harden Modal backdrop drag-dismiss, body scroll lock, nested Escape, background keyboard leaks, and non-2xx modal fallbacks ([634360f](https://github.com/a1exxx779/saaS-future-project/commit/634360f431acddc3892f186059a0763e86eef73a))
* **p2-fe3:** fix non-2xx self-heal spread order, useQueryCache disabled race, honeycomb empty state, and null-safe search filter ([ee11c45](https://github.com/a1exxx779/saaS-future-project/commit/ee11c4574ed322abbd3b70f5f7a122b6c7629939))
* **p2-fe3:** harden partial workload guards, non-2xx AI scan/heal banners, useQueryCache race safety, clipboard fallback, and keyboard sidebar nav ([fca0f6f](https://github.com/a1exxx779/saaS-future-project/commit/fca0f6fa7d65444432dfdcedeff8174f20e1e719))
* **pr-e:** safe image defaults, DB-level append-only audit log, signed chain-head anchors ([7287141](https://github.com/a1exxx779/saaS-future-project/commit/7287141cf43711a574b70ccd961dc702a7b67f58)), closes [#68](https://github.com/a1exxx779/saaS-future-project/issues/68)
* **pr-f:** API docs gating, strict CSP, password policy, TOTP MFA, Slack replay guard, body cap, pinned sync egress ([d213464](https://github.com/a1exxx779/saaS-future-project/commit/d213464823337140a4842ab3524766d3d20c6c1f)), closes [#68](https://github.com/a1exxx779/saaS-future-project/issues/68)
* **pr-g:** signed release images, digest pins, code-split frontend, style ratchet, TS shared components, push agent coverage ([185daf3](https://github.com/a1exxx779/saaS-future-project/commit/185daf322022f641b392cffaa861738ec145e1f0))
* **pre-p3-pr-b:** agent ACK cluster_id binding, Helm RBAC, backup/restore memories, v2 audit hashing, git/nginx packaging, OpenCost routing ([ba8b63e](https://github.com/a1exxx779/saaS-future-project/commit/ba8b63e9460657f61bed7b1e74bdd8f8845ce717))
* **pre-p3-pr-c:** outbound agent token wizard, OIDC router sync, design-token CSS, portaled Modal z-index, and P2 UI surfaces ([a15e93f](https://github.com/a1exxx779/saaS-future-project/commit/a15e93f4a978107d34d73c0aad8fca7104d9451b))
* **pre-p3-pr-d:** E2E telemetry schema & route specs, KinD/Helm/Postgres CI gates, benchmark cleanup, and DR runbook alignment ([2d4d643](https://github.com/a1exxx779/saaS-future-project/commit/2d4d643bb4521bc886a393e0e297b1ac3452f49c))
* **security:** harden PR [#64](https://github.com/a1exxx779/saaS-future-project/issues/64) egress concurrency, migration 010 backfill, multi-context kubeconfig, and OIDC loopback ([8ac1e4f](https://github.com/a1exxx779/saaS-future-project/commit/8ac1e4f48494ca4e1dbf46a31158aef8ce4946c1))
* **sse:** deliver events from sync routes; harden CI ACK poll and README ([709739c](https://github.com/a1exxx779/saaS-future-project/commit/709739c90143baa18ce47e2358d86b00cfd14c41))
* **v3:** concurrency-safe DNS pinning, leader lock Redis recovery, lockout eviction & Helm Secret naming ([a311d58](https://github.com/a1exxx779/saaS-future-project/commit/a311d584905e337af0ba490c3c01233e4d9be8a6))


### Security

* **p0:** enforce invite-only orgs, tenant-scoped settings, SSRF guard, and fail-closed crypto ([c1d5900](https://github.com/a1exxx779/saaS-future-project/commit/c1d590016e6385a726f3c844dd4e72fb47a92b97))
* **p0:** harden proxy forwarding, Redis login lockout, atomic invite claim, and prod DNS fail-closed ([cbb53c3](https://github.com/a1exxx779/saaS-future-project/commit/cbb53c3e7917918c15cb66657b393ab3de5ad5b1))
* **p0:** unify trusted proxy check in audit get_client_ip and preserve provider on verify fallback ([a1436fc](https://github.com/a1exxx779/saaS-future-project/commit/a1436fce8d71c265baa0972f5abb9082721ead66))
* **p2:** block /verify token exfiltration, clear secrets on netloc change & lock Postgres audit chain ([e872f02](https://github.com/a1exxx779/saaS-future-project/commit/e872f02eb877932ef9a721f791c6766d3bc4e443))
* **pre-p3-a:** IP-pinned async egress, kubeconfig sandbox, OIDC & tenancy hardening ([6707775](https://github.com/a1exxx779/saaS-future-project/commit/6707775a5cda5bb9be28e8ba4bea761c27138159))
* **v3-p1:** harden /metrics auth, webhook tenant binding, Helm secret & GitOps credential hygiene ([02f9c92](https://github.com/a1exxx779/saaS-future-project/commit/02f9c92dd357f5d613e72ce45db048c93545dcf6))
* **v3-p2:** pin outbound DNS egress, block CGNAT, fail-closed leader lock & harden login lockout ([364954a](https://github.com/a1exxx779/saaS-future-project/commit/364954a63ce733af828202e4d5d73b4907c39ae2))


### Performance Improvements

* **p1:** offload sync DB calls on hot async routes via run_in_threadpool ([a274321](https://github.com/a1exxx779/saaS-future-project/commit/a274321d8628bcc65059c1c225b8a2a432b3068c))

## [1.13.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.12.0...zelqora-v1.13.0) (2026-11-15)


### Features

* **agent,ci:** unify agent single source of truth, Helm RBAC profiles, and CI polish (Step 12) ([a5e5afb](https://github.com/a1exxx779/saaS-future-project/commit/a5e5afb53ee8b7996302f4e0b9c011b9576a9494))
* **ci:** add parallel PostgreSQL integration job, Compose smoke test, and github-script@v9 ([639771d](https://github.com/a1exxx779/saaS-future-project/commit/639771dbbdb76e348bb492ee242bfe3a972cd782))
* complete target architecture §13 and essential audit gaps §11 ([5939194](https://github.com/a1exxx779/saaS-future-project/commit/59391944f7551021da1cfcc5da75d579592c97b2))
* **devops:** gate deploy on CI, add nginx /api proxy, harden Dockerfiles, and untrack test-results ([8907514](https://github.com/a1exxx779/saaS-future-project/commit/89075149bc80b9d61a2b3c7d4a89af0e42096c60))
* implement phase 4 differentiators for security, finops, rl, and ollama ([2a5b895](https://github.com/a1exxx779/saaS-future-project/commit/2a5b8952dd57fb96165953899d729c4847502613))
* **phase1:** add connection_mode column, return QUEUED on self-heal, and remove testclient IP rate-limit bypass ([d4dac6c](https://github.com/a1exxx779/saaS-future-project/commit/d4dac6caa2c7f7ace8c12a255217c601b419e5c0))
* **phase3:** frontend foundation, real direct-mode, onboarding UX, and enterprise integrations (Steps 17-20) ([ac038c4](https://github.com/a1exxx779/saaS-future-project/commit/ac038c4cfd48a13046b48ebbf8d510fe0ed054b5))
* **security:** add RBAC, multi-tenant org scoping, audit log, and Alembic migration 003 ([ba1d7a3](https://github.com/a1exxx779/saaS-future-project/commit/ba1d7a33a71489cd8864f778de9894ff64c3143a))
* **security:** close API auth gaps, eliminate terminal RCE, validate inputs, and encrypt secrets at rest ([55ccc6a](https://github.com/a1exxx779/saaS-future-project/commit/55ccc6a1f77927317552f846dcd8b48a12bb04e0))
* **sre:** async AI worker, snapshot history, policy engine & auto-rollback (Steps 13-15) ([f82daa4](https://github.com/a1exxx779/saaS-future-project/commit/f82daa4612f5fca60c046bf65be65b4c7e61c381))


### Bug Fixes

* **api:** keep /api/v1/health public for CI, Docker, and load balancer probes ([54c2d50](https://github.com/a1exxx779/saaS-future-project/commit/54c2d50b4616ca1dff7a5948dee2832d646f13c7))
* **ci,security:** add cryptography dep, fix WS auth, remove legacy token defaults, and update E2E/CI auth ([8613826](https://github.com/a1exxx779/saaS-future-project/commit/86138266e13e97c79fa991947f87cbc28331e629))
* **ci:** fix unindented block scalar in pr-bot.yml and use step outputs in deploy.yml ([65eb943](https://github.com/a1exxx779/saaS-future-project/commit/65eb943c22224b782929657ca8af292b3406d625))
* **ci:** use valid aquasecurity/trivy-action@v0.36.0 tag in deploy.yml ([4053de0](https://github.com/a1exxx779/saaS-future-project/commit/4053de091fe17d27fd4465299e397b6a6b891d62))
* **clusters,e2e:** allow agent-push cluster registration without kubeconfig YAML probe and serialize E2E setup ([4f3283e](https://github.com/a1exxx779/saaS-future-project/commit/4f3283ea07bf08b004bbf47615a31a6807596769))
* complete executive report, schema metadata, org SSE, and UI evidence polish ([48d9a85](https://github.com/a1exxx779/saaS-future-project/commit/48d9a85b268c29f5aed478832818429639c12a42))
* **db:** explicitly select psycopg2 driver for postgresql:// URLs in SQLAlchemy and Alembic ([9d5f486](https://github.com/a1exxx779/saaS-future-project/commit/9d5f486ad133b14037d4d9a18c29e1bb80e5772e))
* **migrations:** shorten revision id 003_rbac_audit_schema to fit Postgres VARCHAR(32) ([450ee6a](https://github.com/a1exxx779/saaS-future-project/commit/450ee6a0de2235a3ab58bddd90d5ca0e129a24a1))
* resolve post-audit UI-to-backend, Ollama keyless, and scan policy gaps ([186b8b5](https://github.com/a1exxx779/saaS-future-project/commit/186b8b5b6b6ce3cc7edf2bd8b13ec92ba4de8c11))
* **security,tenant,telemetry:** harden multi-tenant isolation, policy enforcement, live GitOps YAML diff, PVC waste, and Trivy scanner integration ([7fcd77b](https://github.com/a1exxx779/saaS-future-project/commit/7fcd77b67d79fde7182a4e5998365a5a3c794211))
* **security:** bump pinned kubectl to v1.37.2 in agent image to patch CVE-2025-68121 ([73343f9](https://github.com/a1exxx779/saaS-future-project/commit/73343f979ec5697a7ca41d4ae931144bb67fc9c6))
* **security:** upgrade Alpine packages in frontend image to patch CVE-2026-111497 ([dbb3c03](https://github.com/a1exxx779/saaS-future-project/commit/dbb3c03777358d49b0d072b1425e036e3501cd92))
* serve standalone push_agent.py and enforce org scoping on webhook & copilot stats ([2e3559d](https://github.com/a1exxx779/saaS-future-project/commit/2e3559da02ae46df0513df4df4a4d5df417234dc))


### Performance Improvements

* **ci,deploy:** parallelize matrix deploys, add Buildx GHA cache, and remove duplicate builds ([888a25c](https://github.com/a1exxx779/saaS-future-project/commit/888a25cce1608c95d8f03a3b2b4462c5117285aa))

## [1.12.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.11.0...zelqora-v1.12.0) (2026-11-14)


### Features

* **agent:** serve agent.py directly from API for one-liner bootstrap ([4ccc9ba](https://github.com/a1exxx779/saaS-future-project/commit/4ccc9ba5899ac8da3a3ddde7e5665cb59617150b))
* **ai:** ground plug-and-play AI in live container crash logs, events, and precision RCA ([d10525a](https://github.com/a1exxx779/saaS-future-project/commit/d10525a0f55d81c57986e98e86c8e2242d260d21))
* **ai:** implement closed-loop autonomous AI scanning, auto-heal dispatch, and agent verification ack ([6215172](https://github.com/a1exxx779/saaS-future-project/commit/62151726b75c1a453876ba84280f9215c4b8199e))
* **alerts:** add Microsoft Teams webhook support and high-contrast input styling ([9196f0a](https://github.com/a1exxx779/saaS-future-project/commit/9196f0ae9b5201573fe42a67482613421249ab3e))
* **core:** replace heuristic telemetry, MTTR math, and CLI diagnostics with real cluster metrics ([15cc1ea](https://github.com/a1exxx779/saaS-future-project/commit/15cc1ea54b0ffd14fd0c88e0ae6c19674dc6a694))
* **fleet:** implement offline dormant cluster status with cool gray UI styling ([62cb37b](https://github.com/a1exxx779/saaS-future-project/commit/62cb37bbea691d1654764895cc0fbfeedb51863d))
* **reliability:** add DB settings persistence, auto-heal cooldown guard, real workloads, and unified agent ([59a84b3](https://github.com/a1exxx779/saaS-future-project/commit/59a84b3fdbe65fb28d86eb0cf63d9f35b664473b))


### Bug Fixes

* **ui:** unify offline dormant status across 2D Orbit, Honeycomb, Table, and HUD views ([a530662](https://github.com/a1exxx779/saaS-future-project/commit/a5306625a12547ef108f0b01037965b8ddc2bbbd))
* Update README.md ([3b934f8](https://github.com/a1exxx779/saaS-future-project/commit/3b934f8fdb53a9d214033f0e17cc07456f3bca1e))

## [1.11.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.10.0...zelqora-v1.11.0) (2026-08-24)


### Features

* **3d:** add magnetic hover pause, pointer cursor, and full badge hitbox selection ([5d9c35b](https://github.com/a1exxx779/saaS-future-project/commit/5d9c35b29b5bf8f3bedd0ff5307a5a969d54c57a))
* **db:** add db:reset npm script for 1-click clean database slate ([cb69e14](https://github.com/a1exxx779/saaS-future-project/commit/cb69e14837cedf31c08e88d109773da6b5c8e7a1))
* **faq:** add interactive FAQ and enterprise security knowledge base to frontend ([a6d231b](https://github.com/a1exxx779/saaS-future-project/commit/a6d231b58210cf6eb7cbc08603b672305c7b09f5))
* **faq:** add searchable combobox dropdown and tailored self-healing safety entries ([8794e80](https://github.com/a1exxx779/saaS-future-project/commit/8794e806cc750ef27a68d0e23373d5f074e87e94))
* **realtime:** implement 0ms zero-refresh direct in-memory SSE telemetry state merger ([c094921](https://github.com/a1exxx779/saaS-future-project/commit/c09492159da1ae97cf1975198c7f032ff0cae2fa))
* **self-heal:** implement scenario-tailored 1-click self-healing across frontend, backend, and agent ([e89482c](https://github.com/a1exxx779/saaS-future-project/commit/e89482ce97018be393dcfdfa79b12ed7e10e3a6e))


### Bug Fixes

* **demo:** remove try live terminal action on slide 4 to streamline presentation completion ([9af0958](https://github.com/a1exxx779/saaS-future-project/commit/9af095867a9bbaa692cb07a97624e2ca3e27f153))
* **sync:** standardize KPI counters by overall_status and add 45s heartbeat liveness sentinel with SSE broadcast ([899fcbd](https://github.com/a1exxx779/saaS-future-project/commit/899fcbd34d2d71b7cd6c7b1ab9bb9ff9dd9947f0))

## [1.10.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.9.0...zelqora-v1.10.0) (2026-08-24)


### Features

* **ui:** add focus lens filter pills, camera reset button, and keyboard cycling to universe orbit HUD ([dba0259](https://github.com/a1exxx779/saaS-future-project/commit/dba025927a20e84697f07c1a3ac5a9502637beb2))
* **ui:** add searchable ClusterCombobox dynamic finder to 2D and 3D Universe HUD ([24e71f9](https://github.com/a1exxx779/saaS-future-project/commit/24e71f9a964ca9f85afc65736f7871aa95939140))
* **ui:** upgrade 3D universe selection with 5px drag guard, 30px magnetic hitbox, and quick-dock HUD ribbon ([7e5c1d9](https://github.com/a1exxx779/saaS-future-project/commit/7e5c1d97cb7a8e31b3ee799d0f6ccddff07aea4a))


### Bug Fixes

* **ui:** remove 3D pill row clutter and fix combobox popup clipping in bottom dock ([e2d2538](https://github.com/a1exxx779/saaS-future-project/commit/e2d2538d059d660d17caad877e8492a133fd2200))


### Performance Improvements

* **3d:** implement 3D frustum culling, gradient caching, and background tab visibility throttler ([bdbb397](https://github.com/a1exxx779/saaS-future-project/commit/bdbb3978f81e7e7fb8d4b79cc1c610b6c4fb13f6))

## [1.9.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.8.0...zelqora-v1.9.0) (2026-08-22)


### Features

* **ai:** enable dynamic model auto-discovery, auto-recovery on 404, and Groq GPT-OSS presets ([17c21c4](https://github.com/a1exxx779/saaS-future-project/commit/17c21c40c4f4a3adf4e26d958a8c8b7e0d22fef8))
* **ai:** upgrade enterprise SRE knowledge matrix and dynamic remediation prompts in ai_gateway ([6d366cb](https://github.com/a1exxx779/saaS-future-project/commit/6d366cb5d82ea92ecce61d06af5e5a557a922918))
* **ci:** add live CNCF Kubernetes KinD cluster E2E autonomous remediation pipeline and local start scripts ([7db22d5](https://github.com/a1exxx779/saaS-future-project/commit/7db22d514338847dd2f003a061c4e44645044642))
* **copilot:** add Human-in-the-Loop 1-Click Self-Heal Action Cards in Copilot chat ([3796026](https://github.com/a1exxx779/saaS-future-project/commit/37960266bed354b992110dee95d7ac0178da1a92))
* **gitops:** implement searchable branch combobox to prevent UI clutter on large repos ([37212fd](https://github.com/a1exxx779/saaS-future-project/commit/37212fd24fcb7f07590eb8c230d7d9477a4ece11))
* **hardening:** add self-heal idempotency, AI crash signature clustering, and agent backoff with jitter ([17de758](https://github.com/a1exxx779/saaS-future-project/commit/17de758af0c400eb357b15705c418778b49175ff))
* **k8s:** add cluster reuse guard and k8s:stop script shortcut ([b2fd6bf](https://github.com/a1exxx779/saaS-future-project/commit/b2fd6bf5942a70671fe4c9952824da56d171ec43))
* **remediation:** add dynamic self-healing quick actions on cluster card and modal header ([a302344](https://github.com/a1exxx779/saaS-future-project/commit/a30234459447637126a3d547d3d745d9e4a34ff1))
* **ui:** standardize unified '⚡ 1-Click Self-Heal' hero branding across all cluster views ([5193312](https://github.com/a1exxx779/saaS-future-project/commit/5193312042b7efd108407a2caf23ba73b607014b))


### Bug Fixes

* **auth:** permit default master agent secret token for local dev agent push ([5aa67df](https://github.com/a1exxx779/saaS-future-project/commit/5aa67df2c9085168ec253e794420c6572fc51909))
* **ci:** add dynamic polling loop for live KinD cluster rolling restart verification ([5953f0c](https://github.com/a1exxx779/saaS-future-project/commit/5953f0c8f9e039ee7d87b1a3d37763cb722ff0bc))
* **ci:** add ensureReady guard across all E2E specs and unbuffered logging in live KinD job ([5fcf6cf](https://github.com/a1exxx779/saaS-future-project/commit/5fcf6cfec746bf6e7a1faeca6966abf58b6b7e92))
* **ci:** consolidate agent telemetry polling and self-heal verification into single active subshell ([ee4407a](https://github.com/a1exxx779/saaS-future-project/commit/ee4407a586340857749c6974980166b42c9f179f))
* **ci:** fix cluster-id targeting in live KinD self-healing test step ([5f88043](https://github.com/a1exxx779/saaS-future-project/commit/5f880433884319df28d1b2ab89df09fdcfc8ba35))
* **ci:** keep uvicorn backend and agent in same step in live KinD job to prevent subshell termination ([425d733](https://github.com/a1exxx779/saaS-future-project/commit/425d73370575550c9568d12deb3716a44f9f1917))
* **e2e:** add test.beforeAll cluster telemetry seeding and switch to native kind CLI in CI ([7896524](https://github.com/a1exxx779/saaS-future-project/commit/789652435c1a527e3e4f70ec1a39372c1dd1839c))
* **e2e:** harden Playwright config with fixed 1440x900 viewport, timeouts, and beforeEach splash guard ([5fb0105](https://github.com/a1exxx779/saaS-future-project/commit/5fb0105b9a1eabdedfd0eb4899c839f61e4b5064))
* **lint:** remove trailing whitespace on blank line in ai_gateway.py ([b8a6ced](https://github.com/a1exxx779/saaS-future-project/commit/b8a6cedb796b747ff9f6b29b33b3632ec20e3ed0))

## [1.8.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.7.0...zelqora-v1.8.0) (2026-08-20)


### Features

* **db:** enable PostgreSQL multi-instance horizontal scaling with connection pooling and URI normalization ([f19f1b4](https://github.com/a1exxx779/saaS-future-project/commit/f19f1b483af3eaeff4e926b7941227c888174bd2))
* **db:** enable PostgreSQL multi-instance horizontal scaling with connection pooling and URI normalization ([24d21de](https://github.com/a1exxx779/saaS-future-project/commit/24d21de59450bf718725a2847efb267ce1a46f36))
* **events:** harden distributed Event Mesh with auto-reconnection, graceful shutdown, and lifespan hooks ([46dcf24](https://github.com/a1exxx779/saaS-future-project/commit/46dcf24a6a1f1f994dd2715b02560d3a8fad6085))


### Bug Fixes

* **api:** add /heal endpoint route alias for seamless 1-click self-healing ([bae82a2](https://github.com/a1exxx779/saaS-future-project/commit/bae82a23eb802016f5f0f7cd78034d94a97f86e0))
* **ci:** resolve event broadcaster async loop deadlock in redis pubsub test ([68b7b2d](https://github.com/a1exxx779/saaS-future-project/commit/68b7b2dd8d3a5291d674ea1d3946d010298cc695))

## [1.7.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.6.0...zelqora-v1.7.0) (2026-08-17)


### Features

* **api:** implement Kubernetes /healthz and /readyz probes, OpenAPI Swagger tags, and agent handshake endpoint ([4e76271](https://github.com/a1exxx779/saaS-future-project/commit/4e76271eaa46527446392b8c999c9f47284e9f8a))
* **reliability:** implement SQLite WAL mode, 15s WebSocket heartbeat with exponential backoff, and AI circuit-breaker timeouts ([0323b73](https://github.com/a1exxx779/saaS-future-project/commit/0323b73242ad9d4dc6744ca4ca599b2e7fb6d7ea))
* **terminal:** bring True Raw xterm.js PTY Cloud Shell online with live character streaming and tab completion ([89dc2bc](https://github.com/a1exxx779/saaS-future-project/commit/89dc2bc3c4a54042d963c2a6583cf88afa56b5fb))
* **terminal:** expand SRE binary whitelist with netstat, ipconfig, nslookup, systeminfo, and deep diagnose-cluster commands ([4183d72](https://github.com/a1exxx779/saaS-future-project/commit/4183d72c320f17ca1c561e2de431cda3bf5cadee))
* **terminal:** implement Universal Dynamic Socket Resolver with zero-config automatic failover ([f39f705](https://github.com/a1exxx779/saaS-future-project/commit/f39f705d40ce5664bb674908adba5210ec266ed3))
* **ui:** implement Enterprise Fleet Density Engine with Honeycomb Heatmap and Compact Table views ([e5f0dc5](https://github.com/a1exxx779/saaS-future-project/commit/e5f0dc5206a27e7990b30532f5b1162d0aa86b78))
* **ui:** implement Holographic In-Universe Cluster HUD drawer for Fullscreen mode ([551f288](https://github.com/a1exxx779/saaS-future-project/commit/551f288e61a0d68e48d77666e7f4c1d27886926d))
* **ui:** implement Multi-Ring Fibonacci Galaxy and Auto-LOD algorithm for 2D and 3D Fleet Universe ([85d65c0](https://github.com/a1exxx779/saaS-future-project/commit/85d65c016a84bec8e234ed1bca3ac9d060aa4eb7))
* **workloads:** implement Workload Explorer with Failing vs All toggle, predictive pre-crash warnings, and live deployment table ([84347e4](https://github.com/a1exxx779/saaS-future-project/commit/84347e484e241c8cbc5651c2b85bae9463bcc00a))


### Bug Fixes

* **deps:** install and configure uvicorn[standard] with websockets for live PTY streaming ([e221394](https://github.com/a1exxx779/saaS-future-project/commit/e221394adec867baa985f9fd97355be5f1209a2b))
* **frontend:** bind vite to 0.0.0.0 and enable ws proxy for live terminal streaming ([6ae8936](https://github.com/a1exxx779/saaS-future-project/commit/6ae89362f5083d79fddaf70c0a06373c8423cb0b))

## [1.6.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.5.0...zelqora-v1.6.0) (2026-08-16)


### Features

* **gitops:** add dynamic multi-branch selection and custom repository configuration for drift sentinel ([e41ebe4](https://github.com/a1exxx779/saaS-future-project/commit/e41ebe4e1bb1aac8fcb9f1dcbd1b3e23bc088596))
* **gitops:** implement plug-and-play repository connector with dynamic remote branch discovery ([96ae710](https://github.com/a1exxx779/saaS-future-project/commit/96ae7101907759bae5b39a43274fd703a8fce2e7))
* **terminal:** implement Hybrid Dual-Engine Cloud Shell (Pattern A Dynamic SRE REST CLI + Pattern B WebSocket Streaming) ([cbd54dc](https://github.com/a1exxx779/saaS-future-project/commit/cbd54dc320a867a64772b608673bd87045d08a45))


### Bug Fixes

* **gitops:** dynamically discover and populate actual remote branches in drift sentinel dropdown ([f7cd77a](https://github.com/a1exxx779/saaS-future-project/commit/f7cd77a1ef0ca3d663081e3496ecf0561b651641))
* **ui:** import missing RefreshCw icon in SettingsPage to resolve ReferenceError on repo connect ([14b2245](https://github.com/a1exxx779/saaS-future-project/commit/14b224517731ef092f422ba8cfdc28cac411e019))

## [1.5.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.4.0...zelqora-v1.5.0) (2026-08-15)


### Features

* **ai:** add Bring Your Own AI Enterprise Gateway with custom API key, model selection, and latency verification ([8f12c45](https://github.com/a1exxx779/saaS-future-project/commit/8f12c45107253954385cfb7f37d7e12122b6150a))
* **ai:** add Free Autonomous Continuous Self-Learning SRE Engine with episodic incident memory and reinforcement scoring ([628e0eb](https://github.com/a1exxx779/saaS-future-project/commit/628e0eb06772eb1f2f2d2c9bff4bb26c70a05b4f))
* **ai:** expand SRE Copilot reasoning engine with multi-scenario Kubernetes diagnostics and interactive playbooks ([c80f6d3](https://github.com/a1exxx779/saaS-future-project/commit/c80f6d37c1a903163bc67ab4e4a84735af2332dc))
* **ai:** integrate in-browser WebLLM WebGPU neural engine with streaming token generation and zero-overhead fallback ([a0e2edd](https://github.com/a1exxx779/saaS-future-project/commit/a0e2edd4e9976d7989f1e80b4a3c46308b1ce4e7))
* **alerts:** redesign alerts page with intuitive 2-card layout, human-friendly sound labels, and dynamic live status indicators ([5d56d14](https://github.com/a1exxx779/saaS-future-project/commit/5d56d146d89d3595eda5afa1aa312ed3a6ec64dd))
* **copilot:** add interactive multi-turn AI SRE Chat Window with live fleet awareness, markdown formatting, and BYO-AI backend ([037af33](https://github.com/a1exxx779/saaS-future-project/commit/037af33815a077e9c8b8f8ea4fb54a424566a842))
* **resilience:** add global React ErrorBoundary, comprehensive e2e test suite, and unified npm verify script ([e818d56](https://github.com/a1exxx779/saaS-future-project/commit/e818d5645632ed6d14d40a92b86ec6af7b2a9b0a))
* **settings:** add 1-click Groq (Llama 3.3 70B) provider preset for high-speed free neural reasoning ([962aaab](https://github.com/a1exxx779/saaS-future-project/commit/962aaab468808d36e918b9b272441de1e0d64dbc))


### Bug Fixes

* **ci:** update vite preview port/proxy config and e2e test selector for alerts page ([49dc8ce](https://github.com/a1exxx779/saaS-future-project/commit/49dc8ce9b38a71ef561287ce0751bf98a065ebf4))

## [1.4.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.3.0...zelqora-v1.4.0) (2026-08-15)


### Features

* **arch:** decompose monolithic architecture into domain routers, persistent remediation queue, custom hooks, and modular page views ([963673d](https://github.com/a1exxx779/saaS-future-project/commit/963673d8efa9324f79a0b97ed459f70c78a33bcb))
* **cluster:** add pre-flight connection validation and prevent phantom cluster registrations ([c4d4fb6](https://github.com/a1exxx779/saaS-future-project/commit/c4d4fb644bec7da23cee2b440ef83447c50a1457))
* **compat:** add -webkit-backdrop-filter vendor prefixes for Safari and WebKit browser compatibility ([fbf6f46](https://github.com/a1exxx779/saaS-future-project/commit/fbf6f46e47a21f78c483c5bbe39998ce903b130d))
* **fleet:** add bulk disconnect all clusters endpoint and frontend clear fleet action ([c2ac3de](https://github.com/a1exxx779/saaS-future-project/commit/c2ac3de120da51f8e305b02c4f9d0104b5fd70db))
* **reports:** make executive SLA and FinOps report generate dynamically from real and sandbox cluster fleet data ([624bd3b](https://github.com/a1exxx779/saaS-future-project/commit/624bd3be0490fa5bb59d9c4928b4779b252df129))
* **scale:** add distributed multi-replica Redis Pub/Sub adapter to SSE EventBroadcaster and Alembic database migrations scaffolding ([a50d704](https://github.com/a1exxx779/saaS-future-project/commit/a50d704af8758eee248ac6f2c6578fe90d64fe54))
* **security:** implement dynamic agent token registry with cryptographic sha256 cluster isolation and token rotation ([f404eaa](https://github.com/a1exxx779/saaS-future-project/commit/f404eaac2d32407d5761afad92520656acf2ba39))


### Bug Fixes

* **alerts:** wire live cluster telemetry into useAlerts for dynamic sound testing and incident notification ([eb84229](https://github.com/a1exxx779/saaS-future-project/commit/eb8422918e37cabdd81ce585caa2062642b0544b))
* **ci:** format import sorting for ruff linter and add pyyaml dependency ([8a9a64c](https://github.com/a1exxx779/saaS-future-project/commit/8a9a64c92fc28d59aab29378bc8a41d9829b58fc))
* **data:** filter incidents by active clusters and purge orphaned test records from zero-state popup ([44edcbf](https://github.com/a1exxx779/saaS-future-project/commit/44edcbfcd75fb85aa80f64a3331bb743af4f949f))
* **demo:** optimize demo sandbox registration to be instantaneous and pre-seed rich telemetry ([5cf8725](https://github.com/a1exxx779/saaS-future-project/commit/5cf87258992b1e9c0db13dfe1811603776e03042))
* **metrics:** dynamic Header cluster count, dynamic /metrics prometheus and dynamic executive report ([797ab4d](https://github.com/a1exxx779/saaS-future-project/commit/797ab4d76d24c31fa18682db58103fd58b770a0d))
* **reports:** ensure SLA reports clear immediately on cluster deletion and cascade delete orphan incidents ([7c4b00f](https://github.com/a1exxx779/saaS-future-project/commit/7c4b00f7c730dd724eb098d679ffc361d85360a6))

## [1.3.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.2.1...zelqora-v1.3.0) (2026-08-14)


### Features

* **agent:** add standalone outbound push agent script for private clusters ([d82ca05](https://github.com/a1exxx779/saaS-future-project/commit/d82ca0524a349177a713d67f1f0a7d1f922ca3f6))
* **agent:** support running agent from both repo root and backend dir with auto URL formatting ([6df5fef](https://github.com/a1exxx779/saaS-future-project/commit/6df5fef36b8c2f9ccbb79e1da47ccd690dab3aa2))
* **agent:** upgrade agent to 100% zero-dependency Python stdlib engine ([93a0b0a](https://github.com/a1exxx779/saaS-future-project/commit/93a0b0a892fdf67f689e46a30dfdd8eca4d429a2))
* **arch:** implement pristine zero-state across overview/orbit and two-way remote self-healing dispatcher ([3ba12d0](https://github.com/a1exxx779/saaS-future-project/commit/3ba12d0579dcbe1f8a68f311027866b02a3c2bb2))
* **fleet:** add 1-click cluster disconnection and removal endpoint and UI controls ([923ca12](https://github.com/a1exxx779/saaS-future-project/commit/923ca12bc0f38c2b5a515abb259e243c532e67b2))
* **realtime:** implement instant SSE telemetry event broadcaster and resilient multi-container K8s pod scanner ([9d6b688](https://github.com/a1exxx779/saaS-future-project/commit/9d6b688abb22a8398734695e64f667403fdd038c))
* **self-healing:** add structured error trapping, failure classification, and UI diagnostics ([3085bcd](https://github.com/a1exxx779/saaS-future-project/commit/3085bcdf9d0396ea0b59e5c1e77bb12fed1ea0cd))
* **telemetry:** persist and serve live pushed cluster nodes and issues in detail inspector ([b95965b](https://github.com/a1exxx779/saaS-future-project/commit/b95965ba9e01842d5a1a1b051f900a2b0917e900))
* **ui:** convert Pods, Nodes, GitOps, Namespaces, and Resources tabs to 100% dynamic live cluster views ([e144caa](https://github.com/a1exxx779/saaS-future-project/commit/e144caa75d09d869da907439ea5d5df035bf895c))


### Bug Fixes

* **ci:** fix test_detect_gitops_drift test for dynamic cluster DB and add auto-scheme detection in agent ([9dbf7ae](https://github.com/a1exxx779/saaS-future-project/commit/9dbf7aea898dca8ce905a2db968f8765654d3b93))
* **collector:** add 2s connection timeout for remote private cluster IPs ([f988cf7](https://github.com/a1exxx779/saaS-future-project/commit/f988cf70fbfc6471f1cf481639fc084bfb11afbe))
* **collector:** remove all demo seed data and mock injection, ensure 100% genuine cluster telemetry ([525401b](https://github.com/a1exxx779/saaS-future-project/commit/525401b0fe603ce422298d33d30b88351b9a34fd))
* **e2e:** align NamespacesView heading with Playwright E2E assertion ([a6dee62](https://github.com/a1exxx779/saaS-future-project/commit/a6dee62405dd8243c91435cb1c1b2d628d9ebe44))
* **lint:** import NodeStatus, PodIssue, NamespaceUsage schemas in routes.py ([68b4d27](https://github.com/a1exxx779/saaS-future-project/commit/68b4d27058d927e3fb869314faf356e12ef24f04))

## [1.2.1](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.2.0...zelqora-v1.2.1) (2026-08-13)


### Bug Fixes

* **docs:** add GitOps drift sentinel and executive SLA reports to overview ([a5346b4](https://github.com/a1exxx779/saaS-future-project/commit/a5346b491b40187a13888e098ef09652508a4a22))

## [1.2.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.1.0...zelqora-v1.2.0) (2026-08-13)


### Features

* **ui:** orderly aligned header controls, GitOps drift sentinel, SLA report suite, and audio fx polish ([df4584d](https://github.com/a1exxx779/saaS-future-project/commit/df4584d515b1480bdb3b80e5bc77d0ad934c8281))


### Bug Fixes

* **e2e:** add auto gen_uuid to models and match Playwright button selectors ([e944a98](https://github.com/a1exxx779/saaS-future-project/commit/e944a98b8cf22ef9f30a5fada3c287fc093ef78b))
* init_db in test_advanced_features to create tables in CI ([450d11c](https://github.com/a1exxx779/saaS-future-project/commit/450d11cea909a30fa5f058ae8eb5fe87cc85c9c8))

## [1.1.0](https://github.com/a1exxx779/saaS-future-project/compare/zelqora-v1.0.0...zelqora-v1.1.0) (2026-08-13)


### Features

* **agent:** add private cluster telemetry agent, Helm chart, and HTTPS ingestion API ([01e168a](https://github.com/a1exxx779/saaS-future-project/commit/01e168a2af68b65b1c3b07402ed3215463a3e79f))
* **backend:** add 1-click kubeconfig auto-discovery, executive SLA report exporter, K8s event webhook ingestion, and GitOps drift sentinel ([f39ffe4](https://github.com/a1exxx779/saaS-future-project/commit/f39ffe458f93e8acff8529e0cd37cac7395b192e))
* **ci:** add PR Analysis Bot workflow, Ruff linter, and Pytest coverage report ([e28a64d](https://github.com/a1exxx779/saaS-future-project/commit/e28a64dde65f23175302e7bc0449862a13ce6883))
* **ci:** integrate Microsoft Playwright unified API & UI E2E test runner into single GitHub Actions CI workflow (.github/workflows/ci.yml) ([653396b](https://github.com/a1exxx779/saaS-future-project/commit/653396b01634ae9be74cccddcd192a474a1a2f96))
* initial scaffolding for K8s Pulse Multi-Cluster Health Dashboard SaaS ([3e4282b](https://github.com/a1exxx779/saaS-future-project/commit/3e4282b5b57e83e2c405bd8edf09048c82f8139c))
* **phase-10:** implement ZELQORA Real-Time SSE Stream & Emergency Incident Alarm Sentinel (Server-Sent Events endpoint, EventSource listener, sci-fi alarm tone, and red strobe siren) ([9722eaa](https://github.com/a1exxx779/saaS-future-project/commit/9722eaab8e49465c09d8ca6b843044f85568c10a))
* **phase-2:** add PostgreSQL persistence, background telemetry poller, Slack alerting, and Incident Log UI ([836c449](https://github.com/a1exxx779/saaS-future-project/commit/836c44938421e495a41c406a3ead614e420e40ee))
* **phase-3:** add JWT user authentication, bcrypt hashing, multi-tenant cluster isolation, and Auth UI ([28fb6dd](https://github.com/a1exxx779/saaS-future-project/commit/28fb6dd2c6b734fc4161870cd9c48d22cd43f0c8))
* **phase-4:** implement ZELQORA Innovation Suite (AI Copilot 1-liner fixes, Witty alert personas, Cost Leak Radar, Blast Radius dependency flow, and Shareable SLA Scorecard) ([a348090](https://github.com/a1exxx779/saaS-future-project/commit/a348090bd13b125d97e7fe096baebcde1f0f4e7b))
* **phase-5:** implement ZELQORA Enterprise Suite (Container Security Audit, Self-Healing engine, MS Teams/Discord webhooks, Live Events, 24h Trends) ([346c542](https://github.com/a1exxx779/saaS-future-project/commit/346c542118ca5b0f391888f9a43dff22e2ab9c93))
* **phase-6:** implement ZELQORA Production Hardening & SRE Reliability Suite (Deadman's Switch heartbeat monitor, 5m alert cooldown cache, DB pool size 20, staggered polling jitter) ([be34629](https://github.com/a1exxx779/saaS-future-project/commit/be34629a87511849a2508ae219526087ccbcfa4e))
* **phase-7:** implement ZELQORA Backend Enterprise Suite (X-Zelqora-Agent-Token auth, Prometheus /metrics endpoint, dry_run self-heal mode, and timeseries purge worker) ([40ce5e7](https://github.com/a1exxx779/saaS-future-project/commit/40ce5e769bcd942dd97eb639b4231b0d5f328aa4))
* **phase-8:** implement ZELQORA High-Performance Engine (Sub-2ms InMemoryCache, Gzip compression middleware, asyncio.gather webhook batching, composite DB indexes) ([959745a](https://github.com/a1exxx779/saaS-future-project/commit/959745aae4901063361389b0f46a63f591259de9))
* **phase-9:** implement ZELQORA Sci-Fi Audio Synthesizer & Enterprise Buyer Conversion Suite (Web Audio API FX, SVG Energy Particle Beams, Sound Toggle, and Upgrade Modal) ([9849b86](https://github.com/a1exxx779/saaS-future-project/commit/9849b8642619c9323dbe793e1852b5c1ec27de34))
* **providers:** add explicit support for Red Hat OpenShift Enterprise Edition (Azure ARO and OCP) ([7cae9b8](https://github.com/a1exxx779/saaS-future-project/commit/7cae9b8030e8541ab0299062a8b5ea1a773b54ba))
* **ui:** add 3D Cyber WebGL Starfield universe, interactive Kubernetes web terminal modal, and drag-and-drop customizable overview widgets ([818b060](https://github.com/a1exxx779/saaS-future-project/commit/818b0603582454af2aaf034d2d7ba3f39d9a7a41))
* **ui:** add high-converting Welcome SplashScreenModal, 4-step InteractiveDemoShowcase presentation, and seamless sub-modal return flow ([5826837](https://github.com/a1exxx779/saaS-future-project/commit/58268377013b283142ee93e1c8a439e7eb863081))
* **ui:** add in-app DocsModal live cluster connection guide, dedicated NamespacesView with quotas, dynamic HealthMatrix tabs, and peaceful synthesized persona audio profiles ([8f8cd5c](https://github.com/a1exxx779/saaS-future-project/commit/8f8cd5cb0889981369c17cbbda8f50a171b1d505))
* **ui:** add LandingHero component highlighting ZELQORA value propositions and benefits ([1b6dca8](https://github.com/a1exxx779/saaS-future-project/commit/1b6dca829e2749fb651b9447e783facd89884cfc))
* **ui:** add live search filtering, Ctrl+K/Escape keyboard shortcuts, dynamic orbit mapping, clickable AI prompt pills, and interactive alert settings ([8f7062d](https://github.com/a1exxx779/saaS-future-project/commit/8f7062d82d07bf570c3ae0027db7068036e79443))
* **ui:** implement ZELQORA Fleet Universe UI redesign matching high-tech design spec (Sidebar, 3D Solar Orbit Visualizer, 94.2% Dial, Incidents Feed, Health Matrix, World Heatmap, AI Bar) ([152144b](https://github.com/a1exxx779/saaS-future-project/commit/152144b29f135085b9b2ee4393b4b830cc5f5856))


### Bug Fixes

* **ci:** add cache-dependency-path, ghcr permissions, and lowercase repo tag formatting ([e2bb86c](https://github.com/a1exxx779/saaS-future-project/commit/e2bb86c548977cefd62609ef904d7a63a110f99f))
* **ci:** add dynamic curl healthcheck wait loop for ports 8000 and 3000 and refine Playwright locator matching in e2e/api_and_ui.spec.js ([586c448](https://github.com/a1exxx779/saaS-future-project/commit/586c448316a66e70e1ca91e8ea7bdc55fad7846f))
* **ci:** add null check for issue_number and add issues:write permission in pr-bot workflow ([315185f](https://github.com/a1exxx779/saaS-future-project/commit/315185f49701339aba89e11c5b5f8f7bc617d024))
* **ci:** configure explicit public npmjs.org registry for setup-node and npm install in GitHub Actions Playwright workflow ([1c5fd1d](https://github.com/a1exxx779/saaS-future-project/commit/1c5fd1db49fbc01d16eb309971adbbc99cf947a5))
* **ci:** create root package.json and execute Playwright E2E runner directly from workspace root ([b74417f](https://github.com/a1exxx779/saaS-future-project/commit/b74417f779cb22ea52bfc67cab4e84bc89cc2f4d))
* **ci:** delete package-lock.json files containing internal enterprise nexus registry URLs (artifacts.hq.redbull.com) ([9b84fdc](https://github.com/a1exxx779/saaS-future-project/commit/9b84fdcd070b41267e3cff31b0f3ea7553ded36b))
* **ci:** launch FastAPI backend and Vite preview server within same step as Playwright test runner to keep background daemons alive ([5842a8c](https://github.com/a1exxx779/saaS-future-project/commit/5842a8cc56b3310ab949d31c008deb3815fdd4fa))
* **ci:** leverage Playwright webServer manager in playwright.config.js for automatic Vite dev server port 3000 waiting in CI runner ([0b3af03](https://github.com/a1exxx779/saaS-future-project/commit/0b3af035881911e5412624069e62350fb970784c))
* **ci:** remove registry-url from setup-node to prevent npm from requiring NODE_AUTH_TOKEN in GitHub Actions runner ([b324882](https://github.com/a1exxx779/saaS-future-project/commit/b32488264983b28a5dfe2a10b3e581a31af37eda))
* **ci:** replace Playwright webServer shell spawn block with explicit Vite preview build step in ci.yml ([21b033a](https://github.com/a1exxx779/saaS-future-project/commit/21b033a897ec2b1b6aea239f8c86dddeb420c7eb))
* **ci:** run release-please only when pull requests are merged or on push to main ([0fcffae](https://github.com/a1exxx779/saaS-future-project/commit/0fcffae6da819f6ab0707018be8260ab2e7c63d1))
* **ci:** set root release-type to simple and pass GITHUB_TOKEN to release-please action ([d028648](https://github.com/a1exxx779/saaS-future-project/commit/d02864886b24215aa9730280b139f8532f0998db))
* **ci:** simplify release-please configuration to unified root package tracking package.json ([34965fc](https://github.com/a1exxx779/saaS-future-project/commit/34965fcb73fa877373bac0e8205ea2883b792298))
* **ci:** switch frontend Dockerfile to node:20-slim glibc build stage and use github.repository_owner for GHCR login ([7fdd923](https://github.com/a1exxx779/saaS-future-project/commit/7fdd92321035f4729148d09c40d580688aba1964))
* **compose:** remove obsolete version key and switch to postgres:16 ([0b317ac](https://github.com/a1exxx779/saaS-future-project/commit/0b317ac4a15e8b4e077a5e9aedcaf12a8eb92820))
* **docker:** add .dockerignore files to prevent host node_modules from breaking container build ([f92500b](https://github.com/a1exxx779/saaS-future-project/commit/f92500b6945dd485fe458d2917db1d817b0f6a82))
* **docker:** update frontend Dockerfile to use package.json with --legacy-peer-deps preventing ERESOLVE errors in Linux container builds ([8383740](https://github.com/a1exxx779/saaS-future-project/commit/8383740e9a7a82a0e16dff73c7df13b662738c32))
* **docker:** update frontend Dockerfile with dev dependencies install and SPA Nginx config ([b0ac144](https://github.com/a1exxx779/saaS-future-project/commit/b0ac144579e8324b6e88b6d6974f28cc11e5c5ca))
* **e2e:** update Playwright splash tour button locator from 'Explore Fleet Live Demo' to 'Enter Dashboard' ([0992918](https://github.com/a1exxx779/saaS-future-project/commit/0992918606b5dcd60fad4d1dbdef3cd5a57308e5))
* **e2e:** update Playwright test assertions to match enhanced alert persona header and add tests for Docs and Terminal modals ([47eeafc](https://github.com/a1exxx779/saaS-future-project/commit/47eeafc64736ee2e2bb973bac5f5df5ee4f1988a))
* **ui:** fix real-time search filter in FleetUniverseOrbit and 3D Starfield to highlight matches and show dedicated empty states instead of fallback green mocks ([cf2fe9c](https://github.com/a1exxx779/saaS-future-project/commit/cf2fe9c4552e8d9461bccaf975485b1c0ef0865d))
* **ui:** remove 24/7 SRE support bullet point from Enterprise plan and separate RESOURCES, ALERTS, and SETTINGS into distinct dedicated views ([5a41df4](https://github.com/a1exxx779/saaS-future-project/commit/5a41df46db990feadac2425553b0b8df2dfa6fa9))
* **ui:** wire all sidebar tabs, stat card triggers, cluster inspect actions, and AI prompt modals for 100% interactivity ([d2f42fd](https://github.com/a1exxx779/saaS-future-project/commit/d2f42fdbbeaa224db709f0d11987435a1cf81e46))
* **ui:** wire ZoomIn, ZoomOut, Maximize2 fullscreen, and back arrow navigation controls ([5ac622e](https://github.com/a1exxx779/saaS-future-project/commit/5ac622eb216f574d36fe7a407cccc145705aa96d))
