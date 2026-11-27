# 環境への入り方(4 製品で共通)

nginx・Apache httpd・PHP・Node.js のどの手順書でも、「1. 準備」の最初に同じ文を使う。
このファイルのコマンドは、公式ドキュメントで存在と意味を確かめたものだけである(確かめた日: 2026-11-27。AWS CLI は 2.42.4 の公式リファレンスで確かめた)。
このツールは利用者の環境に入らず、コマンドも実行しない。以下は、利用者が自分で環境に入るための案内である。

## commands

```sh
aws ecs list-tasks --cluster <cluster>
aws ecs describe-tasks --cluster <cluster> --tasks <task>
aws ecs execute-command --cluster <cluster> --task <task> --container <container> --interactive --command "/bin/sh"
ssh <user>@<host>
docker ps
docker exec -it <container> sh
```

## prepare.ja

### 環境への入り方

以下は、あなたが自分の環境に入るための案内です。この手順書を作ったツールは、あなたの環境には入らず、コマンドも実行しません。`<cluster>`・`<task>`・`<container>`・`<user>`・`<host>` は、あなたの環境の値に置き換えてください。

#### ECS(ECS Exec)

ECS Exec で、動いているタスクのコンテナに入ります。公式の説明: <https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs-exec.html>

事前に必要なこと(公式の説明による):

- タスクで ECS Exec が有効になっていること。サービスやタスクを作るときに `--enable-execute-command` を付けて有効にします。**すでに動いているタスクには有効にできず、新しく起動するタスクだけが対象です。**
- タスクに、SSM Session Manager に必要な権限を持つタスク用の IAM ロールがあること。
- AWS CLI のバージョンが 1.22.3 以降、または 2.3.6 以降であること。

手順:

1. 対象のタスクを探します。結果はタスクの ARN で返ります(ARN の末尾がタスク ID です)。

   ```sh
   aws ecs list-tasks --cluster <cluster>
   ```

2. タスクで ECS Exec が使える状態か確かめます。出力の `enableExecuteCommand` が `true` で、`ExecuteCommandAgent` の `lastStatus` が `RUNNING` なら使えます。

   ```sh
   aws ecs describe-tasks --cluster <cluster> --tasks <task>
   ```

3. コンテナの中で対話の shell を開きます。`<task>` にはタスクの ID または ARN を入れます。`--container` は、タスクにコンテナが複数あるときに必要です(サイドカーのコンテナがあるときも名前を指定します)。

   ```sh
   aws ecs execute-command --cluster <cluster> --task <task> --container <container> --interactive --command "/bin/sh"
   ```

注意(公式の説明による): ECS Exec で実行したコマンドは root ユーザーで動きます。セッションには 20 分のアイドルタイムアウトがあり、変更できません。

#### EC2(SSH)

サーバーに SSH で入ります。接続先は `[user@]hostname` の形で、利用者は、鍵やパスワードなどの方法で自分の身元をサーバーに示す必要があります(`ssh(1)` の説明による)。コマンドを付けずに実行すると、サーバーのログインシェルが開きます。

```sh
ssh <user>@<host>
```

#### Docker(docker exec)

Docker のホストで、動いているコンテナに入ります。コンテナ名はホストで確かめます(`docker ps` は動いているコンテナの一覧を出します)。

```sh
docker ps
```

```sh
docker exec -it <container> sh
```

`-i` は標準入力を開いたままにし、`-t` は疑似端末を割り当てます。`docker exec` で実行するコマンドは、コンテナの主プロセス(PID 1)が動いている間だけ動きます。コンテナが一時停止していると失敗します。

## prepare.en

### How to get into the environment

The following is a guide for getting into your own environment. The tool that generated this runbook does not access your environment and does not run any command. Replace `<cluster>`, `<task>`, `<container>`, `<user>` and `<host>` with the values of your environment.

#### ECS (ECS Exec)

Use ECS Exec to get into a container of a running task. Official description: <https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs-exec.html>

Prerequisites (according to the official description):

- ECS Exec is turned on for the task. Turn it on by adding `--enable-execute-command` when you create the service or the task. **It cannot be turned on for a task that is already running; it applies only to tasks started afterwards.**
- The task has a task IAM role with the permissions that SSM Session Manager requires.
- The AWS CLI is version 1.22.3 or later, or version 2.3.6 or later.

Steps:

1. Find the target task. The result is returned as task ARNs (the last part of an ARN is the task ID).

   ```sh
   aws ecs list-tasks --cluster <cluster>
   ```

2. Check that ECS Exec is ready for the task. It is ready if `enableExecuteCommand` in the output is `true` and the `lastStatus` of `ExecuteCommandAgent` is `RUNNING`.

   ```sh
   aws ecs describe-tasks --cluster <cluster> --tasks <task>
   ```

3. Open an interactive shell in the container. Put the task ID or the task ARN in `<task>`. `--container` is required when the task has more than one container (also give the name when the task has a sidecar container).

   ```sh
   aws ecs execute-command --cluster <cluster> --task <task> --container <container> --interactive --command "/bin/sh"
   ```

Note (according to the official description): commands run through ECS Exec run as the root user. The session has an idle timeout of 20 minutes, which cannot be changed.

#### EC2 (SSH)

Log in to the server with SSH. The destination is written as `[user@]hostname`, and you must prove your identity to the server by a method such as a key or a password (according to `ssh(1)`). Without a command, it opens the login shell of the server.

```sh
ssh <user>@<host>
```

#### Docker (docker exec)

On the Docker host, get into a running container. Check the container name on the host (`docker ps` lists the running containers).

```sh
docker ps
```

```sh
docker exec -it <container> sh
```

`-i` keeps standard input open and `-t` allocates a pseudo-TTY. A command run with `docker exec` runs only while the container's main process (PID 1) is running. It fails if the container is paused.

## sources

- `aws ecs list-tasks --cluster <cluster>`: https://docs.aws.amazon.com/cli/latest/reference/ecs/list-tasks.html
- `aws ecs describe-tasks --cluster <cluster> --tasks <task>`: https://docs.aws.amazon.com/cli/latest/reference/ecs/describe-tasks.html
- `aws ecs execute-command --cluster <cluster> --task <task> --container <container> --interactive --command "/bin/sh"`: https://docs.aws.amazon.com/cli/latest/reference/ecs/execute-command.html
- `ssh <user>@<host>`: https://man.openbsd.org/ssh.1
- `docker ps`: https://docs.docker.com/reference/cli/docker/container/ls/
- `docker exec -it <container> sh`: https://docs.docker.com/reference/cli/docker/container/exec/
