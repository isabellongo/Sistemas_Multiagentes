from maspy import *
from typing import Any
import random as rnd
from time import sleep
import threading
from threading import Lock, RLock

global_lock = Lock()
end_flag = 0
NUM_VEHICLES = 3
NUM_SPOTS = 2
SPOT_PREFIX = "Vaga_" 
AUCTION_DURATION = 3.0 
PARKING_DURATION = 5.0 


class Estacionamento(Environment): 
    def __init__(self, env_name):
        super().__init__(env_name)
        self.print(f"Iniciando estacionamento com {NUM_SPOTS} vagas") 
        self.percept_lock = RLock()
        self.spot_ids = []
        for i in range(1, NUM_SPOTS + 1):
            spot_name = f"{SPOT_PREFIX}{i}"
            self.spot_ids.append(spot_name)
            self.create(Percept("vaga", (spot_name, "free")))

    def estacionar_vaga(self, calling_agent_id, occupying_agent_id, spot_id):
        with self.percept_lock:
            spot_percept = self.get(Percept("vaga", (spot_id, "free")))
            if spot_percept:
                self.change(spot_percept, (spot_id, occupying_agent_id))
                self.print(f"Ambiente: Vaga {spot_id} OCUPADA por {occupying_agent_id} (requisitado por {calling_agent_id}).")
                return True
            else:
                self.print(f"Ambiente: Vaga {spot_id} NÃO estava 'free' quando {calling_agent_id} tentou ocupá-la para {occupying_agent_id}.")
                return False

    def sair_vaga(self, calling_agent_id, spot_id):
        with self.percept_lock:
            spot_percept = self.get(Percept("vaga", (spot_id, Any)))
            if spot_percept and spot_percept.args[1] != "free":
                current_occupant = spot_percept.args[1]
                if current_occupant == calling_agent_id:
                     self.print(f"Vaga {spot_id} ficou livre (liberada por {calling_agent_id}).")
                     self.change(spot_percept, (spot_id, "free"))
                else:
                     self.print(f"ERRO: Agente {calling_agent_id} tentou liberar vaga {spot_id} ocupada por {current_occupant}.")
            elif spot_percept and spot_percept.args[1] == "free":
                 self.print(f"AVISO: Agente {calling_agent_id} tentou liberar vaga {spot_id}, mas ela JÁ estava livre.")
            else:
                self.print(f"ERRO: Agente {calling_agent_id} tentou liberar vaga {spot_id}, mas o percept não foi encontrado.")
                if not self.get(Percept("vaga", (spot_id, Any))):
                     self.print(f"Forçando criação da vaga {spot_id} como 'free'.")
                     self.create(Percept("vaga", (spot_id, "free")))



class GerenteDeVaga(Agent): 
    def __init__(self, agt_name):
        super().__init__(agt_name)
        self.spot_ids = [f"{SPOT_PREFIX}{i}" for i in range(1, NUM_SPOTS + 1)]
        self.add(Belief("indice_vaga_atual", len(self.spot_ids) - 1))
        self.add(Goal("iniciar_proximo_leilao"))

        self.current_auction_spot = None
        self.bids = []
        self.auction_lock = RLock()

    @pl(gain, Goal("iniciar_proximo_leilao"), Belief("indice_vaga_atual", Any))
    def verificar_proxima_vaga(self, src, current_index):

        next_index = (current_index + 1) % len(self.spot_ids)
        next_spot_id = self.spot_ids[next_index]

        old_belief = self.get(Belief("indice_vaga_atual", current_index))
        if old_belief: self.rm(old_belief)
        self.add(Belief("indice_vaga_atual", next_index))

        spot_belief = self.get(Belief("vaga", (next_spot_id, Any), "Estacionamento"))

        if spot_belief and spot_belief.args and spot_belief.args[1] == "free":
            self.print(f"Gerente: Vaga {next_spot_id} está livre. Iniciando leilão.")
            with self.auction_lock:
                self.current_auction_spot = next_spot_id
                self.bids = []
            self.send(broadcast, achieve, Goal("leilao_para_vaga", next_spot_id), "EstacionamentoChannel")
            timer_thread = threading.Thread(target=self.temporizador_leilao, args=(next_spot_id, AUCTION_DURATION))
            timer_thread.start()

        else: 
            sleep(0.05)
            self.add(Goal("iniciar_proximo_leilao"))

    def temporizador_leilao(self, spot_id, duration):
        sleep(duration)
        with self.auction_lock:
            if self.current_auction_spot == spot_id:

                self.add(Goal("avaliar_lances", spot_id))


    @pl(gain, Goal("enviar_lance", (Any, Any)))
    def receber_lance(self, src_vehicle, bid_data):
        spot_id, bid_value = bid_data
        with self.auction_lock:
            if self.current_auction_spot == spot_id:
                self.bids.append((bid_value, src_vehicle))


    @pl(gain, Goal("avaliar_lances", Any))
    def avaliar_lances(self, src, spot_id_from_goal):

        trigger_goal = self.get(Goal("avaliar_lances", spot_id_from_goal))
        if trigger_goal: self.rm(trigger_goal)

        winner_agent = None

        with self.auction_lock:
            current_bids = list(self.bids)
            self.current_auction_spot = None
            self.bids = []

            if not current_bids:
                self.print(f"Nenhum lance recebido para {spot_id_from_goal}.")
                self.add(Goal("iniciar_proximo_leilao"))
                return

            current_bids.sort(key=lambda x: x[0], reverse=True)

            winner_bid, winner_agent = current_bids[0]
            losers = [bidder for bid, bidder in current_bids[1:]]

            self.print(f"Vencedor para {spot_id_from_goal}: {winner_agent} com lance R${winner_bid}")

            success = self.estacionar_vaga(winner_agent, spot_id_from_goal)

            if success:
                self.send(winner_agent, achieve, Goal("voce_ganhou", spot_id_from_goal), "EstacionamentoChannel")
                for loser in losers:
                    self.send(loser, tell, Belief("voce_perdeu", spot_id_from_goal), "EstacionamentoChannel")
            else:
                self.print(f"ERRO CRÍTICO: Falha ao ocupar {spot_id_from_goal} no ambiente após leilão!")
                all_bidders = [bidder for bid, bidder in current_bids]
                for bidder in all_bidders:
                     self.send(bidder, tell, Belief("leilao_falhou", spot_id_from_goal), "EstacionamentoChannel")

            self.add(Goal("iniciar_proximo_leilao"))



class VeiculoAutonomo(Agent): 
    def __init__(self, agt_name, max_budget):
        super().__init__(agt_name)
        self.read_all_mail=True


        self.add(Belief("orcamento", max_budget))

        self.add(Belief("status", "searching"))
        self.print(f"Iniciado. Orcamento max: R${max_budget}") 
        self.connected_to = None
        self.parked_at_spot = None


    @pl(gain, Goal("leilao_para_vaga", Any), Belief("status", "searching"))
    def receber_anuncio_leilao(self, src_manager, spot_id, current_status_tuple):

        budget_belief = self.get(Belief("orcamento", Any))
        if not budget_belief:
            self.print("ERRO: Nao tenho orcamento definido!") 
            return
        my_bid = budget_belief.args
        self.print(f"Leilao aberto para vaga {spot_id}. Enviando meu lance de R${my_bid}.") # String ajustada

        searching_belief = self.get(Belief("status","searching"))
        if searching_belief: self.rm(searching_belief)

        self.add(Belief("status", "bidding"))

        self.send(src_manager, achieve, Goal("enviar_lance", (spot_id, my_bid)), "EstacionamentoChannel")



    @pl(gain, Goal("voce_ganhou", Any))
    def eu_ganhei(self, src_manager, spot_id):

        current_status_belief = self.get(Belief("status", Any))
        current_status = current_status_belief.args if current_status_belief else None

        if current_status == "bidding":
            self.rm(current_status_belief)
        elif current_status == "searching":
             self.print(f"AVISO: Recebi vitoria para {spot_id} (estava 'searching'). Aceitando (race condition).") # String ajustada
             self.rm(current_status_belief)
        else:
             self.print(f"Recebi vitoria para {spot_id}, mas status atual e {current_status}. Ignorando.") # String ajustada
             return

        self.print(f"Show! Ganhei o leilao pela vaga {spot_id}. Estacionando por {PARKING_DURATION}s.") # String ajustada
        self.add(Belief("status", "parked"))
        self.parked_at_spot = spot_id

        self.connect_to("Estacionamento")
        self.connected_to = "Estacionamento"

        leave_thread = threading.Thread(target=self.temporizador_saida, args=(spot_id, PARKING_DURATION))
        leave_thread.start()

    def temporizador_saida(self, spot_id, duration):
         sleep(duration)
         if Admin().sys_running:

              parked_belief = self.get(Belief("status", "parked"))
              if parked_belief and self.parked_at_spot == spot_id:
                   self.print(f"Tempo esgotado. Saindo da vaga {spot_id}...")
                   self.sair_vaga(spot_id)
                   self.parked_at_spot = None
                   self.rm(parked_belief)
                   self.add(Belief("status", "searching"))
                   self.print("Voltei a procurar.") 


    @pl(gain, Belief("voce_perdeu", Any))
    def eu_perdi(self, src_manager, spot_id):
        bidding_belief = self.get(Belief("status", "bidding"))
        if not bidding_belief:
            return
        self.rm(bidding_belief)
        self.add(Belief("status", "searching"))

 
    @pl(gain, Belief("leilao_falhou", Any))
    def leilao_falhou_plano(self, src_manager, spot_id):
        bidding_belief = self.get(Belief("status", "bidding"))
        if not bidding_belief:
            return
        self.print(f"Manager informou falha no leilao para {spot_id}. Procurando de novo...") # String ajustada
        self.rm(bidding_belief)
        self.add(Belief("status", "searching"))

def main(num_vehicles: int = NUM_VEHICLES, num_spots: int = NUM_SPOTS):
    global end_flag
    end_flag = 0

    print(f"Iniciando simulacao com {num_vehicles} veiculos e {num_spots} vagas.") # String ajustada

    park_ch = Channel("EstacionamentoChannel")
    park_env = Estacionamento("Estacionamento")
    manager = GerenteDeVaga("GerenteDeVaga")

    vehicle_list = []
    for i in range(num_vehicles):
        max_budget = rnd.randint(10, 30)
        veh = VeiculoAutonomo(f"Veh_{i+1}", max_budget)
        vehicle_list.append(veh)

    Admin().connect_to(manager, [park_ch, park_env])
    Admin().connect_to(vehicle_list, [park_ch, park_env])

    print("\n--- Iniciando Sistema MASPY --- (Pressione Ctrl+C para parar)\n")
    try:
        Admin().start_system()
        while Admin().sys_running:
            sleep(1)
    except KeyboardInterrupt:
        print("\n--- Interrupcao pelo usuario detectada ---") # String ajustada
    finally:
        print("--- Encerrando Sistema MASPY ---")
        if Admin().sys_running:
            Admin().stop_all_agents()
        print("--- Sistema Encerrado ---")


if __name__ == "__main__":
    main()